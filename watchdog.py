"""Run independently of the shop, preferably on another host."""

import asyncio
import json
import logging
import os
from pathlib import Path

import aiohttp
from aiogram import Bot
from aiogram.exceptions import TelegramAPIError, TelegramRetryAfter
from dotenv import dotenv_values


async def announce(bot, admins, previous, path, ok):
    for admin in admins:
        key = str(admin)
        if previous.get(key, True) == ok:
            continue
        try:
            await bot.send_message(
                admin,
                "✅ اتصال ربات فروشگاه و دیتابیس برقرار شد."
                if ok
                else "⚠️ پایشگر به فروشگاه سالم دسترسی ندارد. فرایند بات، اتصال تلگرام، وب و دیتابیس را بررسی کنید.",
            )
        except TelegramRetryAfter as exc:
            await asyncio.sleep(exc.retry_after + 1)
            break
        except TelegramAPIError as exc:
            logging.warning("Alert unavailable for %s (%s)", admin, type(exc).__name__)
            continue
        previous[key] = ok
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(previous))
        tmp.replace(path)


async def monitor():
    cfg = {**dotenv_values(".env.monitor"), **os.environ}
    url = cfg["SHOP_READY_URL"]
    admins = [int(v.strip()) for v in cfg["ALERT_ADMIN_IDS"].split(",") if v.strip()]
    interval = max(5, int(cfg.get("CHECK_SECONDS", "10")))
    path = Path(cfg.get("ALERT_STATE_FILE", "watchdog-state.json"))
    previous = json.loads(path.read_text()) if path.exists() else {}
    async with (
        Bot(cfg["ALERT_BOT_TOKEN"]) as bot,
        aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=5)) as http,
    ):
        while True:
            try:
                async with http.get(url) as r:
                    ok = r.status == 200 and (await r.json()).get("ready") is True
            except (aiohttp.ClientError, TimeoutError, ValueError):
                ok = False
            await announce(bot, admins, previous, path, ok)
            await asyncio.sleep(interval)


if __name__ == "__main__":
    asyncio.run(monitor())
