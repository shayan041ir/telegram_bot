import asyncio
import logging

from aiogram import Bot, Dispatcher, F
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import ErrorEvent

from config import settings
from database import init_db
from delivery import router as delivery_router
from handlers.admin import router as admin_router
from handlers.menu import router as menu_router
from handlers.products import router as products_router
from handlers.start import router as start_router
from store import ShopError


def dispatcher():
    dp = Dispatcher(storage=MemoryStorage())

    dp.message.filter(F.chat.type == "private")
    dp.callback_query.filter(F.message.chat.type == "private")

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
    dp = dispatcher()
    try:
        await dp.start_polling(bot)
    finally:
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())
