from aiogram import Router
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import Message
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from config import settings
from database import transaction
from keyboards.main_menu import main_menu
from models import User

router = Router()


@router.message(CommandStart())
async def start(message: Message, state: FSMContext):
    await state.clear()
    tg = message.from_user
    for attempt in range(2):
        try:
            async with transaction() as s:
                u = await s.scalar(select(User).where(User.telegram_id == tg.id))
                if not u:
                    u = User(telegram_id=tg.id)
                    s.add(u)
                u.username, u.first_name, u.last_name = (
                    tg.username,
                    tg.first_name,
                    tg.last_name,
                )
            break
        except IntegrityError:
            if attempt:
                raise
    await message.answer(
        f"{tg.first_name} عزیز، به {settings.shop_name} خوش آمدید. 🎬",
        reply_markup=main_menu(tg.id in settings.admins),
    )


@router.message(Command("cancel"))
async def cancel(message: Message, state: FSMContext):
    await state.clear()
    await message.answer(
        "ورود اطلاعات بسته شد.",
        reply_markup=main_menu(message.from_user.id in settings.admins),
    )
