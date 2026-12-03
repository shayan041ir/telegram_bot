import logging
from datetime import datetime, timedelta, timezone

from aiogram import Router
from aiogram.exceptions import TelegramAPIError
from aiogram.types import ChatJoinRequest
from sqlalchemy import select

from database import SessionLocal, transaction
from models import Block, Channel, Invite, Order, User
from store import ShopError, audit

router = Router()

log = logging.getLogger(__name__)


async def notify(bot, chat_id, message, **kwargs):
    try:
        await bot.send_message(chat_id, message, **kwargs)
        return True
    except TelegramAPIError as exc:
        log.warning(
            "Notification unavailable for chat %s (%s)", chat_id, type(exc).__name__
        )
        return False


async def deliver(bot, oid, tg_id=None, actor=None):
    async with SessionLocal() as s:
        order = await s.get(Order, oid)
        user = await s.get(User, order.user_id) if order else None
        if not user or (tg_id is not None and tg_id != user.telegram_id):
            raise ShopError("سفارش پیدا نشد.")
        if await s.get(Block, user.id):
            raise ShopError("دریافت لینک برای این حساب متوقف شده است.")
        channels = (
            await s.scalars(
                select(Channel)
                .where(Channel.product_id == order.product_id, Channel.is_active)
                .order_by(Channel.id)
            )
        ).all()
    if not channels:
        raise ShopError("سفارش محفوظ است. برای فعال‌سازی کانال به پشتیبانی پیام بدهید.")
    try:
        for channel in channels:
            expiry = datetime.now(timezone.utc) + timedelta(hours=1)
            invite = await bot.create_chat_invite_link(
                channel.chat_id,
                creates_join_request=True,
                expire_date=expiry,
                name=f"order-{oid}",
            )
            async with transaction() as s:
                s.add(
                    Invite(
                        order_id=oid,
                        channel_id=channel.id,
                        url=invite.invite_link,
                        expires=expiry.replace(tzinfo=None),
                    )
                )
            await bot.send_message(
                user.telegram_id,
                f"{order.title} · {channel.title}\n"
                f"لینک شخصی سفارش #{oid}، معتبر تا یک ساعت\n{invite.invite_link}",
            )
    except TelegramAPIError as exc:
        raise ShopError(
            "تحویل کامل نشد. سفارش محفوظ است. از حساب کاربری دوباره لینک بگیرید."
        ) from exc
    async with transaction() as s:
        row = await s.get(Order, oid, with_for_update=True)
        row.delivered = True
        if actor:
            audit(s, actor, f"ارسال دوباره سفارش #{oid}")


@router.chat_join_request()
async def join(request: ChatJoinRequest):
    if not request.invite_link:
        return
    async with SessionLocal() as s:
        invite = await s.scalar(
            select(Invite).where(Invite.url == request.invite_link.invite_link)
        )
        if not invite or invite.url != request.invite_link.invite_link:
            return
        order = await s.get(Order, invite.order_id)
        channel = await s.get(Channel, invite.channel_id)
        owner = await s.get(User, order.user_id)
        allowed = (
            invite.expires > datetime.now(timezone.utc).replace(tzinfo=None)
            and channel.is_active
            and channel.product_id == order.product_id
            and channel.chat_id == request.chat.id
            and owner.telegram_id == request.from_user.id
            and not await s.get(Block, owner.id)
        )
    if allowed:
        await request.approve()
    else:
        await request.decline()
