"""Private, allowlisted Telegram controls for the additional shop operations."""

import json
import re

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from backup import last_backup
from communications import (
    DEFAULT_REPORT,
    EXAMPLE,
    channel_id,
    check_admin,
    message_payload,
    public_url,
    send_payload,
    validate_template,
)
from config import settings
from database import SessionLocal, transaction
from dispatch_queue import STATES, change_job, draft, progress
from keyboards.main_menu import buttons
from models import BotOptions, Campaign, DispatchItem, JoinChannel, Shop
from monitoring import online
from store import ShopError

router = Router()
router.message.filter(F.from_user.id.in_(settings.admins))
router.callback_query.filter(F.from_user.id.in_(settings.admins))
MENU = [
    ("مدیریت عضویت اجباری", "join"),
    ("تنظیمات پشتیبانی", "support"),
    ("ارسال پیام همگانی", "broadcast"),
    ("چنل گزارشات خرید", "reports"),
    ("وضعیت ربات", "status"),
]


class Input(StatesGroup):
    field = State()
    message = State()


def keyboard(rows, back="a:home"):
    return buttons(rows + [("⬅️ بازگشت", back), ("❌ لغو عملیات", "a:home")])


def enabled(flag):
    return "فعال" if flag else "غیرفعال"


async def show(m, section, offset=0):
    async with SessionLocal() as s:
        cfg = await s.get(BotOptions, 1)
        if section == "join":
            text = "مدیریت عضویت اجباری · " + enabled(cfg.require_join)
            rows = [
                ("افزودن کانال", "x:edit:channel:0"),
                (
                    "غیرفعال کردن" if cfg.require_join else "فعال کردن",
                    f"x:set:require_join:{int(not cfg.require_join)}",
                ),
            ]
            entities = (
                await s.scalars(
                    select(JoinChannel).order_by(JoinChannel.id).offset(offset).limit(9)
                )
            ).all()
            rows += [
                (f"{ch.title} · {enabled(ch.active)}", f"x:channel:{ch.id}")
                for ch in entities[:8]
            ]
        elif section == "support":
            account = (await s.get(Shop, 1)).support
            text = f"تنظیمات پشتیبانی · {enabled(cfg.support_on)}\n{cfg.support_text or 'متن پیش‌فرض'}\nآیدی: {account or '—'}\nلینک: {cfg.support_url or '—'}"
            rows = [
                ("تغییر متن", "x:edit:support_text"),
                ("تغییر آیدی", "x:edit:support"),
                ("تغییر لینک", "x:edit:support_url"),
                (
                    "غیرفعال کردن" if cfg.support_on else "فعال کردن",
                    f"x:set:support_on:{int(not cfg.support_on)}",
                ),
            ]
        elif section == "reports":
            counts = dict(
                (
                    await s.execute(
                        select(DispatchItem.status, func.count())
                        .where(DispatchItem.order_id != None)
                        .group_by(DispatchItem.status)
                    )
                ).all()
            )
            text = (
                f"چنل گزارشات خرید · {enabled(cfg.report_on)}\nکانال: {cfg.report_chat or 'تنظیم نشده'}\n"
                f"ارسال شده: {counts.get('sent', 0)} · در صف: {counts.get('pending', 0)} · ناموفق: {counts.get('failed', 0)} · نامشخص: {counts.get('uncertain', 0)}"
            )
            rows = [
                ("تنظیم کانال", "x:edit:report_chat"),
                ("ویرایش متن گزارش", "x:edit:report_template"),
                ("پیش‌نمایش گزارش", "x:example"),
                (
                    "غیرفعال کردن" if cfg.report_on else "فعال کردن",
                    f"x:set:report_on:{int(not cfg.report_on)}",
                ),
                ("حذف کانال گزارش", "x:clearreport"),
                ("بازیابی گزارش‌های ناموفق", "x:retryreports"),
            ]
        elif section == "broadcast":
            text = f"ارسال پیام همگانی\nفاصله ارسال‌ها: {cfg.send_interval} ثانیه"
            rows = [
                ("ساخت پیام جدید", "x:compose"),
                ("تنظیم فاصله ارسال", "x:edit:send_interval"),
            ]
            entities = (
                await s.scalars(
                    select(Campaign)
                    .where((Campaign.status != "draft") | (Campaign.admin == m.chat.id))
                    .order_by(Campaign.id.desc())
                    .offset(offset)
                    .limit(9)
                )
            ).all()
            rows += [
                (f"ارسال #{j.id} · {STATES[j.status]}", f"x:job:{j.id}")
                for j in entities[:8]
            ]
        elif section == "status":
            text = (
                f"وضعیت ربات: {'آنلاین' if await online() else 'در انتظار پاسخ تازهٔ تلگرام'}\nدیتابیس: متصل\n"
                f"آخرین پاسخ موفق دریافت رویداد (UTC): {cfg.last_poll or 'هنوز ثبت نشده'}\nآخرین پشتیبان: {last_backup()}"
            )
            rows = [("تازه‌سازی", "x:status")]
        else:
            raise ShopError("بخش نامعتبر است.")
        if section in ("join", "broadcast"):
            if offset:
                rows.append(("قبلی", f"x:{section}:{max(0, offset - 8)}"))
            if len(entities) > 8:
                rows.append(("بعدی", f"x:{section}:{offset + 8}"))
    await m.answer(text, reply_markup=keyboard(rows))


PROMPTS = {
    "title": "نام نمایشی کانال را وارد کنید.",
    "chat_id": "شناسهٔ عددی کانال عضویت را وارد کنید.",
    "link": "لینک عضویت کانال را بفرستید.",
    "support_text": "متن پشتیبانی را وارد کنید.",
    "support": "آیدی تلگرام پشتیبانی را وارد کنید.",
    "support_url": "لینک ارتباط با پشتیبانی را با https:// وارد کنید.",
    "report_chat": "بات را با مجوز ارسال پست مدیر کانال گزارش کنید و شناسهٔ عددی کانال را بفرستید.",
    "report_template": "متن گزارش را بفرستید. متغیرهای مجاز:\n{buyer} شناسه پوشیده · {product} نام پک · {amount} مبلغ · {order} سفارش · {date} زمان · {bot} نام کاربری ربات",
    "send_interval": "فاصله بین دو ارسال را از ۱ تا ۶۰ ثانیه وارد کنید.",
}


def group(name):
    if name.startswith("support"):
        return "support"
    if name.startswith("report"):
        return "reports"
    return "join" if name == "channel" else "broadcast"


async def prompt(m, state, data):
    await state.set_state(Input.field)
    await state.set_data(data)
    k = data["keys"][data["step"]]
    old = data["values"].get(k)
    rows = []
    if old:
        rows.append(("حفظ مقدار فعلی", "x:keep"))
    if k in ("support", "support_url", "support_text", "report_template"):
        rows.append(("پاک کردن و استفاده از پیش‌فرض", "x:empty"))
    await m.answer(
        PROMPTS[k] + (f"\nمقدار فعلی: {old}" if old else ""),
        reply_markup=keyboard(rows, "x:previous"),
    )


async def edit(m, state, name, rid):
    keys = ["title", "chat_id", "link"] if name == "channel" else [name]
    if name != "channel" and name not in (
        "support",
        "support_text",
        "support_url",
        "report_chat",
        "report_template",
        "send_interval",
    ):
        raise ShopError("تنظیم نامعتبر است.")
    async with SessionLocal() as s:
        obj = (
            await s.get(JoinChannel, rid)
            if name == "channel"
            else await s.get(Shop if name == "support" else BotOptions, 1)
        )
        if rid and not obj:
            raise ShopError("کانال پیدا نشد.")
        values = {k: str(getattr(obj, k) or "") for k in keys} if obj else {}
    await prompt(m, state, dict(name=name, rid=rid, keys=keys, values=values, step=0))


async def accept(m, state, d, value):
    k = d["keys"][d["step"]]
    value = value.strip()
    if k == "title" and not 1 <= len(value) <= 120:
        raise ShopError("نام کانال باید ۱ تا ۱۲۰ نویسه باشد.")
    if k in ("chat_id", "report_chat"):
        value = channel_id(value)
        await check_admin(m.bot, value, k == "report_chat")
    if k == "link" or (k == "support_url" and value):
        value = public_url(value, k == "link")
    if k == "support":
        value = value.lstrip("@")
        if value and not re.fullmatch(r"[A-Za-z0-9_]{5,32}", value):
            raise ShopError("آیدی تلگرام معتبر وارد کنید.")
    if k == "support_text" and len(value) > 2400:
        raise ShopError("متن پشتیبانی حداکثر ۲۴۰۰ نویسه است.")
    if k == "report_template" and value:
        validate_template(value)
    if k == "send_interval":
        if not value.isdecimal() or len(value) > 2 or not 1 <= int(value) <= 60:
            raise ShopError("عددی بین ۱ تا ۶۰ وارد کنید.")
        value = int(value)
    d["values"][k] = value
    d["step"] += 1
    if d["step"] < len(d["keys"]):
        await prompt(m, state, d)
        return
    name = d["name"]
    try:
        async with transaction() as s:
            if name == "channel":
                row = (
                    await s.get(JoinChannel, d["rid"], with_for_update=True)
                    if d["rid"]
                    else JoinChannel()
                )
                if not row:
                    raise ShopError("کانال حذف شده است.")
                for field in d["keys"]:
                    setattr(row, field, d["values"][field])
                s.add(row)
            else:
                obj = await s.get(
                    Shop if name == "support" else BotOptions, 1, with_for_update=True
                )
                setattr(obj, k, value)
    except IntegrityError as exc:
        raise ShopError(
            "این شناسهٔ کانال قبلاً ثبت شده است. به مرحلهٔ شناسه برگردید."
        ) from exc
    await state.clear()
    await m.answer("تنظیمات ثبت شد.")
    await show(m, group(name))


async def job_view(m, jid):
    job, msg = await progress(jid)
    rows = [("تازه‌سازی", f"x:job:{jid}")]
    if job.status == "draft" and job.admin == m.chat.id:
        await send_payload(m.bot, m.chat.id, json.loads(job.payload))
        rows = [
            ("✅ تأیید و شروع ارسال", f"x:confirm:{jid}"),
            ("❌ لغو این ارسال", f"x:cancel:{jid}"),
        ]
    elif job.status == "active":
        rows.append(("توقف ارسال", f"x:pause:{jid}"))
    elif job.status == "paused":
        rows.append(("ادامه ارسال", f"x:resume:{jid}"))
    kb = (
        buttons(rows + [("⬅️ بازگشت", "x:broadcast")])
        if job.status == "draft"
        else keyboard(rows, "x:broadcast")
    )
    await m.answer(msg, reply_markup=kb)


@router.callback_query(F.data.startswith("x:"))
async def click(c: CallbackQuery, state: FSMContext):
    await c.answer()
    m = c.message
    parts = c.data.split(":")[1:]
    op = parts[0]
    if op in ("previous", "keep", "empty"):
        d = await state.get_data()
        if await state.get_state() != Input.field.state:
            raise ShopError("فرم بسته شده است.")
        if op == "previous":
            if d["step"]:
                d["step"] -= 1
                await prompt(m, state, d)
            else:
                await state.clear()
                await show(m, group(d["name"]))
        else:
            await accept(
                m,
                state,
                d,
                str(d["values"].get(d["keys"][d["step"]], "")) if op == "keep" else "",
            )
        return
    await state.clear()
    if op in {section for _, section in MENU}:
        await show(m, op, int(parts[1]) if len(parts) > 1 else 0)
    elif op == "edit":
        await edit(m, state, parts[1], int(parts[2]) if len(parts) > 2 else 0)
    elif op == "set":
        key = parts[1]
        section = {
            "require_join": "join",
            "support_on": "support",
            "report_on": "reports",
        }[key]
        async with transaction() as s:
            cfg = await s.get(BotOptions, 1, with_for_update=True)
            if key == "report_on" and parts[2] == "1" and not cfg.report_chat:
                raise ShopError("ابتدا کانال گزارش را ثبت کنید.")
            setattr(cfg, key, parts[2] == "1")
        await show(m, section)
    elif op in ("channel", "toggle", "remove", "delete"):
        rid = int(parts[1])
        async with transaction() as s:
            ch = await s.get(JoinChannel, rid, with_for_update=True)
            if not ch:
                raise ShopError("کانال حذف شده است.")
            if op == "toggle":
                ch.active = parts[2] == "1"
            elif op == "delete":
                await s.delete(ch)
        if op == "remove":
            await m.answer(
                f"کانال «{ch.title}» حذف شود؟",
                reply_markup=keyboard([("تأیید حذف", f"x:delete:{rid}")], "x:join"),
            )
        elif op == "channel":
            await m.answer(
                f"{ch.title}\n{ch.chat_id}\n{ch.link}\n{enabled(ch.active)}",
                reply_markup=keyboard(
                    [
                        ("ویرایش", f"x:edit:channel:{rid}"),
                        (
                            "غیرفعال کردن" if ch.active else "فعال کردن",
                            f"x:toggle:{rid}:{int(not ch.active)}",
                        ),
                        ("حذف کانال", f"x:remove:{rid}"),
                    ],
                    "x:join",
                ),
            )
        else:
            await show(m, "join")
    elif op == "example":
        async with SessionLocal() as s:
            template = (await s.get(BotOptions, 1)).report_template or DEFAULT_REPORT
        await m.answer(
            template.format(**EXAMPLE), reply_markup=keyboard([], "x:reports")
        )
    elif op in ("clearreport", "retryreports"):
        await m.answer(
            "این عملیات انجام شود؟",
            reply_markup=keyboard([("تأیید", f"x:yes:{op}")], "x:reports"),
        )
    elif op == "yes":
        async with transaction() as s:
            if parts[1] == "clearreport":
                cfg = await s.get(BotOptions, 1, with_for_update=True)
                cfg.report_on, cfg.report_chat = False, None
            elif parts[1] == "retryreports":
                from sqlalchemy import update

                await s.execute(
                    update(DispatchItem)
                    .where(
                        DispatchItem.order_id != None, DispatchItem.status == "failed"
                    )
                    .values(status="pending", attempts=0, due=None)
                )
        await show(m, "reports")
    elif op == "compose":
        await state.set_state(Input.message)
        await m.answer(
            "متن، عکس یا ویدئو را همراه با توضیح دلخواه بفرستید. ابتدا پیش‌نمایش را می‌بینید.",
            reply_markup=keyboard([], "x:broadcast"),
        )
    elif op == "job":
        await job_view(m, int(parts[1]))
    elif op in ("confirm", "pause", "cancel", "resume"):
        jid = int(parts[1])
        await change_job(jid, op, c.from_user.id)
        await job_view(m, jid)


@router.message(Input.field)
async def typed(m: Message, state: FSMContext):
    if not m.text:
        raise ShopError("مقدار متنی وارد کنید.")
    await accept(m, state, await state.get_data(), m.text)


@router.message(Input.message)
async def compose(m: Message, state: FSMContext):
    jid = await draft(m.from_user.id, message_payload(m))
    await state.clear()
    await job_view(m, jid)
