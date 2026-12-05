import logging
import re

from aiogram.exceptions import TelegramAPIError
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup
from sqlalchemy import select

from config import settings
from database import SessionLocal
from models import BotOptions, JoinChannel

PROMPT = "برای استفاده از ربات، ابتدا در کانال‌های زیر عضو شوید."


def destination(text):
    match = re.fullmatch(r"/start(?:@\w+)?\s+pack_(\d{1,10})", text or "")
    return match[1] if match else ""


async def gate(handler, event, data):
    if event.from_user is None or event.from_user.id in settings.admins:
        return await handler(event, data)
    click = isinstance(event, CallbackQuery)
    m = event.message if click else event
    if not m or m.chat.type != "private":
        return await handler(event, data)
    async with SessionLocal() as s:
        cfg = await s.get(BotOptions, 1)
        channels = (
            (
                await s.scalars(
                    select(JoinChannel)
                    .where(JoinChannel.active)
                    .order_by(JoinChannel.id)
                )
            ).all()
            if cfg.require_join
            else []
        )
    missing = []
    unavailable = False
    for ch in channels:
        try:
            member = await event.bot.get_chat_member(ch.chat_id, event.from_user.id)
            if member.status in ("creator", "administrator", "member") or (
                member.status == "restricted" and member.is_member
            ):
                continue
        except TelegramAPIError as exc:
            unavailable = True
            logging.warning(
                "Membership check failed for channel %s (%s)", ch.id, type(exc).__name__
            )
        missing.append(ch)
    if not missing:
        return await handler(event, data)
    pid = destination(m.text) if not click else ""
    if click and re.fullmatch(r"joined:\d{0,10}", event.data or ""):
        pid = event.data.split(":")[1]
    if not click and re.match(r"^/start(?:@\w+)?(?:\s|$)", m.text or ""):
        from handlers.start import register

        await register(event.from_user)
    rows = [
        [InlineKeyboardButton(text="عضویت در " + c.title, url=c.link)] for c in missing
    ]
    rows.append(
        [InlineKeyboardButton(text="بررسی عضویت", callback_data="joined:" + pid)]
    )
    if click:
        await event.answer(
            "بررسی عضویت کامل نشد."
            if unavailable
            else "هنوز عضو همهٔ کانال‌های فعال نیستید."
        )
    await m.answer(
        PROMPT
        + (
            "\nبررسی دسترسی فعلاً ممکن نیست؛ کمی بعد دوباره تلاش کنید."
            if unavailable
            else ""
        ),
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
    )
