"""Offline Bot API plus the real SQL transactions. Optional empty MySQL database."""

import asyncio
import os
import tempfile
import unittest
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

tmp = tempfile.TemporaryDirectory()
os.environ.update(
    DATABASE_URL=os.environ.get(
        "FILMSHOP_TEST_URL", f"sqlite+aiosqlite:///{tmp.name}/suite.db"
    ),
    BOT_TOKEN="123456:offline_test_token",
    ADMIN_IDS="987,988",
    WEB_PASSWORD="offline-test-secret-value",
    LEGACY_COIN_TOMAN="1000",
)

from aiogram import Bot
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.exceptions import TelegramBadRequest
from aiogram.methods import SendMessage
from aiogram.types import Update
from sqlalchemy import func, inspect, select

from bot import dispatcher
from config import settings
from database import SessionLocal, engine, init_db
from delivery import deliver
from keyboards.main_menu import ACCOUNT, ADMIN, CATALOG, HISTORY
from management import save, screen
from models import Ledger, Order, Payment, User, Wallet
from store import (
    DONE,
    Insufficient,
    ShopError,
    adjust,
    purchase,
    request_payment,
    review,
    submit_photo,
)


class Offline(AiohttpSession):
    def __init__(self):
        super().__init__()
        self.calls = []

    async def make_request(self, bot, method, timeout=None):
        self.calls.append(method)
        return True


class SalesFlow(unittest.IsolatedAsyncioTestCase):
    async def test_store(self):
        async with engine.connect() as conn:
            self.assertFalse(
                await conn.run_sync(lambda c: inspect(c).get_table_names()),
                "Use an empty scratch database",
            )
        await init_db()
        session = Offline()
        bot = Bot(settings.bot_token, session=session)
        dp = dispatcher()

        async def event(tg, content, kind="message"):
            who = {
                "id": tg,
                "first_name": "مینا",
                "username": "mina_test",
                "is_bot": False,
            }
            m = {
                "message_id": 9,
                "from": who,
                "chat": {"id": tg, "type": "private"},
                "date": datetime.now(timezone.utc),
            }
            if kind == "callback":
                obj = {
                    "callback_query": {
                        "id": "901",
                        "from": who,
                        "message": m,
                        "data": content,
                        "chat_instance": "a",
                    }
                }
            elif kind == "photo":
                obj = {
                    "message": dict(
                        m,
                        photo=[
                            dict(
                                file_id=content,
                                file_unique_id=content,
                                width=20,
                                height=20,
                            )
                        ],
                    )
                }
            else:
                obj = {"message": dict(m, text=content)}
            await dp.feed_update(
                bot,
                Update.model_validate(dict(update_id=44, **obj), context={"bot": bot}),
            )
            return session.calls[-1]

        def button(msg, label):
            return next(
                b.callback_data
                for row in msg.reply_markup.inline_keyboard
                for b in row
                if label in b.text
            )

        async def click(tg, msg, label):
            return await event(tg, button(msg, label), "callback")

        await event(10, "/start")
        await event(11, "/start")
        self.assertNotIn("مدیریت فروشگاه", (await event(10, ADMIN)).text)
        home = await event(987, ADMIN)
        await click(987, home, "افزودن دسته‌بندی")
        confirm = await event(987, "مستند")
        await click(987, confirm, "تأیید")
        await click(987, home, "افزودن پک")
        await event(987, "پک دریا")
        await event(987, "۵۰٬۰۰۰")
        self.assertIn("لینک", (await event(987, "https://example.org")).text)
        cats = await event(987, "https://t.me/+original")
        confirm = await click(987, cats, "مستند")
        self.assertIn(
            "۵۰۰۰۰", confirm.text.translate(str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹"))
        )
        await click(987, confirm, "تأیید")
        self.assertIn("ابتدا", (await screen("drop:cat:1")).text)
        await save(
            "edit:shop:1",
            dict(
                card="۰" * 16,
                owner="تست",
                guide="واریز آزمایشی",
                presets="50000 100000",
                support="support_test",
            ),
            987,
            bot,
            "cfg",
        )
        catalog = await event(10, CATALOG)
        products = await click(10, catalog, "مستند")
        detail = await click(10, products, "پک دریا")
        short = await click(10, detail, "موجودی")
        self.assertIn("افزایش", short.reply_markup.inline_keyboard[0][0].text)
        amounts = await click(10, short, "افزایش")
        await click(10, amounts, "دلخواه")
        for value in ("۴۹۹۹۹", "۱۰۰۰۰۰۰۱"):
            self.assertIn("شارژ", (await event(10, value)).text)
        self.assertIn("تست", (await event(10, "۱۵۰٬۰۰۰")).text)
        async with SessionLocal() as s:
            self.assertEqual((await s.get(Wallet, 10)).balance, 0)
        await event(10, "receipt1", "photo")
        pictures = [x for x in session.calls if x.__api_method__ == "sendPhoto"]
        self.assertEqual({x.chat_id for x in pictures}, {987, 988})
        self.assertIn("mina_test", pictures[0].caption)
        # Reject, resubmit same request; a stale approval may not approve the new image.
        await click(988, pictures[0], "رد")
        await event(10, "retry:1", "callback")
        await event(10, "receipt2", "photo")
        self.assertEqual((await click(987, pictures[0], "تأیید")).text, DONE)
        results = await asyncio.gather(
            review(1, 2, True), review(1, 2, True), return_exceptions=True
        )
        self.assertEqual(sum(isinstance(r, ShopError) for r in results), 1)
        self.assertIn("۱۵۰,۰۰۰", (await event(10, ACCOUNT)).text)
        orders = await asyncio.gather(purchase(10, 1, 50000), purchase(10, 1, 50000))
        self.assertEqual(orders[0].id, orders[1].id)
        listing = await event(10, HISTORY)
        self.assertIn("۵۰,۰۰۰", listing.text)
        self.assertIn("+original", (await click(10, listing, "دریافت مجدد")).text)
        # Direct card payment freezes product and bank information before the receipt.
        bill = await click(11, detail, "کارت به کارت")
        self.assertIn("۵۰,۰۰۰", bill.text)
        for key, value in [
            ("title", "نسخه جدید"),
            ("price_toman", "80000"),
            ("link", "https://t.me/+newversion"),
        ]:
            await save(f"field:{key}:1", {key: value}, 987, bot, key)
        with self.assertRaises(ShopError):
            await purchase(11, 1, 80000)
        await event(11, "direct1", "photo")
        direct_photo = [x for x in session.calls if x.__api_method__ == "sendPhoto"][-1]
        await click(987, direct_photo, "رد")
        async with SessionLocal() as s:
            self.assertEqual(await s.scalar(select(func.count(Order.id))), 1)
        await event(11, "retry:2", "callback")
        await event(11, "direct2", "photo")
        direct_photo = [x for x in session.calls if x.__api_method__ == "sendPhoto"][-1]
        await click(987, direct_photo, "تأیید")
        self.assertEqual((await click(988, direct_photo, "تأیید")).text, DONE)
        async with SessionLocal() as s:
            old = await s.scalar(select(Order).where(Order.method == "card"))
            oid = old.id
            self.assertEqual(
                (old.title, old.price, old.category, old.links, old.method),
                ("پک دریا", 50000, "مستند", "https://t.me/+original", "card"),
            )
            self.assertEqual((await s.get(Wallet, 11)).balance, 0)
            self.assertEqual((await s.get(Wallet, 10)).balance, 100000)
            self.assertEqual(await s.scalar(select(func.count(Ledger.id))), 2)
        with self.assertRaises(ShopError):
            await deliver(bot, oid, 10)
        await save("run:off:prod:1", {}, 987, bot, "off")
        self.assertIn("هنوز پکی ندارد", (await click(11, catalog, "مستند")).text)
        await event(12, "/start")
        with self.assertRaises(ShopError):
            await purchase(12, 1, 80000)
        await save("run:archive:prod:1", {}, 987, bot, "delete")
        await save("run:archive:cat:1", {}, 987, bot, "deletecat")
        self.assertIn("+original", (await event(11, f"link:{oid}", "callback")).text)
        async with SessionLocal() as s:
            uid = await s.scalar(select(User.id).where(User.telegram_id == 10))
        for path, val in [("add", 20000), ("subtract", 10000)]:
            await save(
                f"balance:{path}:{uid}",
                {"amount": str(val), "reason": "آزمون"},
                987,
                bot,
                path,
            )
        with self.assertRaises(Insufficient):
            await adjust(uid, -110001, "آزمون", 987)
        await save(f"run:block:usr:{uid}", {}, 987, bot, "block")
        with self.assertRaises(ShopError):
            await request_payment(10, 50000)
        self.assertIn("پرداخت‌شده", (await event(10, HISTORY)).text)
        await save(f"run:unblock:usr:{uid}", {}, 987, bot, "unblock")
        p = await request_payment(10, 50000)
        with self.assertRaises(ShopError):
            await submit_photo(
                10, SimpleNamespace(file_id="receipt1", file_unique_id="receipt1")
            )
        bad = AsyncMock()
        bad.send_message.side_effect = TelegramBadRequest(
            method=SendMessage(chat_id=11, text="x"), message="offline"
        )
        with self.assertRaises(ShopError):
            await deliver(bad, oid, 11)
        await engine.dispose()
        await init_db()
        async with SessionLocal() as s:
            self.assertEqual((await s.get(Wallet, 10)).balance, 110000)
            self.assertEqual((await s.get(Payment, p.id)).status, "waiting")
        self.assertIn("+original", (await event(11, f"link:{oid}", "callback")).text)
        await bot.session.close()
        await engine.dispose()
