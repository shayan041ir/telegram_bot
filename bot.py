import asyncio
import logging

from aiogram import Bot, Dispatcher, F
from aiogram.fsm.storage.memory import SimpleEventIsolation
from aiogram.types import ErrorEvent

from config import settings
from database import engine, init_db
from delivery import router as delivery_router
from dispatch_queue import worker
from fsm_storage import SQLStorage
from handlers.admin import router as admin_router
from handlers.menu import router as menu_router
from handlers.operations import router as ops_router
from handlers.products import router as products_router
from handlers.start import router as start_router
from keyboards.main_menu import ACCOUNT, ADMIN, CATALOG, GUIDE, HISTORY, SUPPORT
from membership import gate
from monitoring import PollHeartbeat
from store import ShopError


def dispatcher():
    dp = Dispatcher(storage=SQLStorage(), events_isolation=SimpleEventIsolation())

    dp.message.filter(F.chat.type == "private")
    dp.callback_query.filter(F.message.chat.type == "private")

    dp.message.outer_middleware(gate)
    dp.callback_query.outer_middleware(gate)

    @dp.message.outer_middleware()
    async def navigate(handler, event, data):
        if event.text in (
            ACCOUNT,
            ADMIN,
            CATALOG,
            GUIDE,
            HISTORY,
            SUPPORT,
        ) and data.get("raw_state"):
            await data["state"].clear()
            data["raw_state"] = None
        return await handler(event, data)

    @dp.error()
    async def handle_error(event: ErrorEvent):
        if not isinstance(event.exception, ShopError):
            raise event.exception
        update = event.update
        if update.callback_query:
            await update.callback_query.message.answer(str(event.exception))
        elif update.message:
            await update.message.answer(str(event.exception))

    dp.include_router(start_router)
    dp.include_router(admin_router)
    dp.include_router(ops_router)
    dp.include_router(products_router)
    dp.include_router(menu_router)
    dp.include_router(delivery_router)

    return dp


async def main():
    logging.basicConfig(level=logging.INFO)
    if not settings.admins:
        raise ValueError("ADMIN_IDS را برای بررسی رسیدها تنظیم کنید.")
    await init_db()

    bot = Bot(
        token=settings.bot_token,
    )
    bot.session.middleware(PollHeartbeat())
    dp = dispatcher()
    sender = asyncio.create_task(worker(bot))
    try:
        await dp.start_polling(bot)
    finally:
        sender.cancel()
        await asyncio.gather(sender, return_exceptions=True)
        await bot.session.close()
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
