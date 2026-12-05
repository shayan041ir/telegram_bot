import logging
import time

from aiogram.methods import GetUpdates

from communications import now
from database import SessionLocal, transaction
from models import BotOptions


class PollHeartbeat:
    def __init__(self):
        self.last = 0

    async def __call__(self, make_request, bot, method):
        result = await make_request(bot, method)
        if isinstance(method, GetUpdates) and time.monotonic() - self.last >= 5:
            try:
                async with transaction() as s:
                    (await s.get(BotOptions, 1)).last_poll = now()
                self.last = time.monotonic()
            except Exception:
                logging.exception("Cannot store successful polling heartbeat")
        return result


async def online():
    async with SessionLocal() as s:
        cfg = await s.get(BotOptions, 1)
        return bool(
            cfg and cfg.last_poll and (now() - cfg.last_poll).total_seconds() < 45
        )
