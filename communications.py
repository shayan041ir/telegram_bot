import json
import re
from datetime import datetime, timezone
from string import Formatter
from urllib.parse import urlparse

from aiogram.exceptions import TelegramAPIError
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, MessageEntity

from database import SessionLocal
from models import BotOptions, DispatchItem, Shop, User
from store import ShopError


def now():
    return datetime.now(timezone.utc).replace(tzinfo=None)


DEFAULT_REPORT = """🎬 گزارش خرید موفق ✅

خرید شما با موفقیت ثبت شد.
از اعتماد شما سپاسگزاریم ❤️

👤 شناسه خریدار: {buyer}
🎞 محصول خریداری شده: {product}
💳 مبلغ پرداخت شده: {amount} تومان
🔖 شماره سفارش: #{order}
📅 تاریخ خرید: {date}

📥 برای ثبت سفارش مشابه، از دکمه زیر استفاده کنید.

🤖 ربات: @{bot}"""

EXAMPLE = dict(
    buyer="823•••••06",
    product="پک نمونه",
    amount="600,000",
    order="5142",
    date="2026-12-05 19:09",
    bot="FilmShopBot",
)


def validate_template(value):
    try:
        for _, name, spec, conversion in Formatter().parse(value):
            if name is not None and (name not in EXAMPLE or spec or conversion):
                raise ValueError
        value.format(**EXAMPLE)
    except (ValueError, KeyError, IndexError) as exc:
        raise ShopError("فقط از متغیرهای معرفی‌شده استفاده کنید.") from exc
    if not value.strip() or len(value) > 1800:
        raise ShopError("متن گزارش باید بین ۱ تا ۱۸۰۰ نویسه باشد.")
    # Bound expanded Telegram message length even with a long product name.
    worst = {
        k: "x" * n
        for k, n in dict(
            buyer=20, product=180, amount=24, order=20, date=16, bot=32
        ).items()
    }
    if len(value.format(**worst).encode("utf-16-le")) // 2 > 4096:
        raise ShopError("متن نهایی گزارش بیش از حد طولانی می‌شود.")
    return value


def channel_id(raw):
    if not re.fullmatch(r"-100[0-9]{5,15}", raw):
        raise ShopError("شناسه عددی کانال با ‎-100 شروع می‌شود.")
    return int(raw)


def public_url(raw, telegram=False):
    if telegram:
        if not re.fullmatch(
            r"https://t\.me/(?:\+[\w-]+|joinchat/[\w-]+|[A-Za-z0-9_]{5,32})",
            raw,
            re.ASCII,
        ):
            raise ShopError("لینک کانال را به شکل https://t.me/... وارد کنید.")
    else:
        try:
            p = urlparse(raw)
        except ValueError as exc:
            raise ShopError("لینک معتبر با https:// وارد کنید.") from exc
        if (
            p.scheme != "https"
            or not p.hostname
            or p.username
            or p.password
            or any(c.isspace() for c in raw)
        ):
            raise ShopError("لینک معتبر با https:// وارد کنید.")
    if len(raw) > (255 if telegram else 512):
        raise ShopError("لینک طولانی است.")
    return raw


def url_button(label, url):
    return InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text=label, url=url)]]
    )


async def support_reply(m):
    async with SessionLocal() as s:
        cfg = await s.get(BotOptions, 1)
        account = (await s.get(Shop, 1)).support
    if not cfg.support_on:
        return await m.answer(
            "پشتیبانی در حال حاضر غیرفعال است. لطفاً بعداً مراجعه کنید."
        )
    url = cfg.support_url or (f"https://t.me/{account}" if account else "")
    if not url and not cfg.support_text:
        return await m.answer("راه ارتباط با پشتیبانی به‌زودی در همین بخش اعلام می‌شود.")
    text = (
        cfg.support_text
        or "برای پیگیری سفارش یا پرداخت با پشتیبانی فروشگاه در تماس باشید."
    )
    if account:
        text += f"\n@{account}"
    return await m.answer(
        text, reply_markup=url_button("ارتباط با پشتیبانی", url) if url else None
    )


def message_payload(m):
    if m.photo:
        kind, file_id = "photo", m.photo[-1].file_id
    elif m.video:
        kind, file_id = "video", m.video.file_id
    elif m.text:
        kind, file_id = "text", None
    else:
        raise ShopError("یک متن، عکس یا ویدئو بفرستید.")
    entities = (m.entities if kind == "text" else m.caption_entities) or []
    return dict(
        kind=kind,
        file=file_id,
        text=m.text or m.caption or "",
        entities=[e.model_dump(mode="json", exclude_none=True) for e in entities],
    )


async def send_payload(bot, target, data):
    if data["kind"] == "report":
        username = (await bot.me()).username
        text = data["template"].format(**data["fields"], bot=username)
        return await bot.send_message(
            target,
            text,
            reply_markup=url_button(
                "🎬 مشاهده پک", f"https://t.me/{username}?start=pack_{data['pid']}"
            ),
        )
    ents = [MessageEntity.model_validate(v) for v in data["entities"]]
    if data["kind"] == "text":
        return await bot.send_message(target, data["text"], entities=ents)
    send = bot.send_photo if data["kind"] == "photo" else bot.send_video
    return await send(target, data["file"], caption=data["text"], caption_entities=ents)


async def record_sale(s, order):
    cfg = await s.get(BotOptions, 1)
    if not cfg.report_on or not cfg.report_chat:
        return
    await s.refresh(order, attribute_names=["created_at"])
    user = await s.get(User, order.user_id)
    digits = str(user.telegram_id)
    masked = (
        digits[:3] + "•" * (len(digits) - 5) + digits[-2:]
        if len(digits) >= 7
        else "••••"
    )
    data = dict(
        kind="report",
        pid=order.product_id,
        template=cfg.report_template or DEFAULT_REPORT,
        fields=dict(
            buyer=masked,
            product=order.title,
            amount=f"{order.price:,}",
            order=str(order.id),
            date=order.created_at.strftime("%Y-%m-%d %H:%M"),
        ),
    )
    s.add(
        DispatchItem(
            order_id=order.id,
            target=cfg.report_chat,
            payload=json.dumps(data, ensure_ascii=False),
        )
    )


async def check_admin(bot, chat_id, posting=False):
    try:
        chat = await bot.get_chat(chat_id)
        me = await bot.get_chat_member(chat_id, bot.id)
    except TelegramAPIError as exc:
        raise ShopError(
            "کانال در دسترس نیست. شناسه و مدیر بودن بات را بررسی کنید."
        ) from exc
    if chat.type != "channel" or me.status not in ("administrator", "creator"):
        raise ShopError("بات باید مدیر کانال انتخاب‌شده باشد.")
    if (
        posting
        and me.status != "creator"
        and not getattr(me, "can_post_messages", False)
    ):
        raise ShopError("مجوز ارسال پست در کانال گزارش را فعال کنید.")
