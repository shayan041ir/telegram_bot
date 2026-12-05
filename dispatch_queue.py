"""One sequential sender in the polling process; durable audience and flood cooldown."""

import asyncio
import json
import logging
from datetime import timedelta

from aiogram.exceptions import (
    TelegramAPIError,
    TelegramBadRequest,
    TelegramForbiddenError,
    TelegramNetworkError,
    TelegramRetryAfter,
    TelegramServerError,
)
from sqlalchemy import func, literal, or_, select, update

from communications import now, send_payload
from database import SessionLocal, transaction
from models import Block, BotOptions, Campaign, DispatchItem, Unreachable, User
from store import ShopError

STATES = {
    "draft": "پیش‌نمایش",
    "active": "در حال ارسال",
    "paused": "متوقف",
    "done": "پایان‌یافته",
    "cancelled": "لغوشده",
}


async def draft(admin, payload):
    async with transaction() as s:
        job = Campaign(admin=admin, payload=json.dumps(payload, ensure_ascii=False))
        s.add(job)
        await s.flush()
        audience = select(
            literal(job.id), User.telegram_id, literal("pending"), literal(0)
        ).where(
            ~select(Block.user_id).where(Block.user_id == User.id).exists(),
            ~select(Unreachable.telegram_id)
            .where(Unreachable.telegram_id == User.telegram_id)
            .exists(),
        )
        await s.execute(
            DispatchItem.__table__.insert().from_select(
                ["campaign_id", "target", "status", "attempts"],
                audience,
                include_defaults=False,
            )
        )
        return job.id


async def change_job(jid, action, actor):
    before, after = {
        "confirm": ("draft", "active"),
        "cancel": ("draft", "cancelled"),
        "pause": ("active", "paused"),
        "resume": ("paused", "active"),
    }[action]
    async with transaction() as s:
        job = await s.get(Campaign, jid, with_for_update=True)
        if (
            not job
            or job.status != before
            or (before == "draft" and job.admin != actor)
        ):
            raise ShopError("این عملیات برای وضعیت فعلی ارسال معتبر نیست.")
        job.status = after
        if after == "cancelled":
            await s.execute(
                update(DispatchItem)
                .where(DispatchItem.campaign_id == jid)
                .values(status="cancelled")
            )


async def progress(jid):
    async with SessionLocal() as s:
        job = await s.get(Campaign, jid)
        if not job:
            raise ShopError("ارسال پیدا نشد.")
        return job, await summary(s, job)


async def summary(s, job):
    counts = dict(
        (
            await s.execute(
                select(DispatchItem.status, func.count())
                .where(DispatchItem.campaign_id == job.id)
                .group_by(DispatchItem.status)
            )
        ).all()
    )
    failed = counts.get("failed", 0) + counts.get("uncertain", 0)
    msg = (
        f"ارسال #{job.id} · {STATES[job.status]}\nکل مخاطبان: {sum(counts.values())}\n"
        f"موفق: {counts.get('sent', 0)}\nناموفق: {failed}\nمسدود یا غیرقابل‌دسترسی: {counts.get('unreachable', 0)}\n"
        f"باقی‌مانده: {counts.get('pending', 0) + counts.get('sending', 0)}"
    )
    if counts.get("uncertain"):
        msg += f"\nاز ناموفق‌ها، نتیجه نامشخص پس از قطع فرایند: {counts['uncertain']}"
    return msg


async def recover():
    async with transaction() as s:
        # A previous process may have sent these immediately before dying.
        await s.execute(
            update(DispatchItem)
            .where(DispatchItem.status == "sending")
            .values(status="uncertain")
        )


async def take():
    async with transaction() as s:
        cfg = await s.get(BotOptions, 1)
        if cfg.retry_until and cfg.retry_until > now():
            return None
        entry = await s.scalar(
            select(DispatchItem)
            .outerjoin(Campaign, Campaign.id == DispatchItem.campaign_id)
            .where(
                DispatchItem.status == "pending",
                or_(DispatchItem.due == None, DispatchItem.due <= now()),
                or_(DispatchItem.campaign_id == None, Campaign.status == "active"),
            )
            .order_by(DispatchItem.order_id.is_(None), DispatchItem.id)
            .limit(1)
            .with_for_update()
        )
        if not entry:
            return None
        if entry.campaign_id:
            blocked = await s.scalar(
                select(Block.user_id)
                .join(User, User.id == Block.user_id)
                .where(User.telegram_id == entry.target)
            )
            if blocked or await s.get(Unreachable, entry.target):
                entry.status = "unreachable"
                return None
            payload = (await s.get(Campaign, entry.campaign_id)).payload
        else:
            payload = entry.payload
        entry.status = "sending"
        entry.attempts += 1
        return entry, json.loads(payload), cfg.send_interval


async def finish_jobs():
    async with transaction() as s:
        job = await s.scalar(
            select(Campaign)
            .where(
                Campaign.status == "active",
                ~select(DispatchItem.id)
                .where(
                    DispatchItem.campaign_id == Campaign.id,
                    DispatchItem.status.in_(("pending", "sending")),
                )
                .exists(),
            )
            .order_by(Campaign.id)
            .limit(1)
            .with_for_update()
        )
        if not job:
            return
        job.status = "done"
        message = await summary(s, job)
        payload = dict(kind="text", text=message, entities=[])
        s.add(
            DispatchItem(
                target=job.admin, payload=json.dumps(payload, ensure_ascii=False)
            )
        )


async def tick(bot):
    await finish_jobs()
    item = await take()
    if not item:
        return 1
    entry, payload, interval = item
    status, delay, flood = "sent", 0, False
    try:
        await send_payload(bot, entry.target, payload)
    except TelegramRetryAfter as exc:
        delay = exc.retry_after + 1
        status, flood = "pending", True
    except TelegramForbiddenError:
        status = "unreachable" if entry.campaign_id else "failed"
    except TelegramBadRequest as exc:
        gone = any(
            term in str(exc).lower()
            for term in ("chat not found", "user is deactivated", "bot was blocked")
        )
        status = "unreachable" if gone and entry.campaign_id else "failed"
    except (TelegramNetworkError, TelegramServerError, TimeoutError):
        delay = min(180, 2**entry.attempts)
        status = "pending" if entry.attempts < 5 else "failed"
    except TelegramAPIError:
        status = "failed"
    async with transaction() as s:
        row = await s.get(DispatchItem, entry.id, with_for_update=True)
        row.status = status
        row.due = now() + timedelta(seconds=delay) if delay else None
        if flood:
            (await s.get(BotOptions, 1)).retry_until = row.due
            row.attempts -= 1
        if status == "unreachable" and not await s.get(Unreachable, entry.target):
            s.add(Unreachable(telegram_id=entry.target))
    return max(1, interval)


async def worker(bot):
    recovery_needed = True
    while True:
        try:
            if recovery_needed:
                await recover()
                recovery_needed = False
            delay = await tick(bot)
        except Exception:
            logging.exception("Telegram queue processing failed")
            recovery_needed = True
            delay = 5
        await asyncio.sleep(delay)
