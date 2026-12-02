from aiogram import Router
from aiogram.filters import CommandStart
from aiogram.types import Message
from sqlalchemy import select

from database import SessionLocal
from models import User
from keyboards.main_menu import main_menu
from config import settings

router = Router()

@router.message(CommandStart())
async def start_handler(message: Message):
    tg_user = message.from_user
    async with SessionLocal() as session:
        result = await session.execute(
            select(User).where(User.telegram_id == tg_user.id)
        )
        user = result.scalar_one_or_none()

        if user is None:
            user = User(
                telegram_id=tg_user.id,
                username=tg_user.username,
                first_name=tg_user.first_name or "",
                last_name=tg_user.last_name,
            )
            session.add(user)
        else:
            user.username = tg_user.username
            user.first_name = tg_user.first_name or ""
            user.last_name = tg_user.last_name

        await session.commit()

    await message.answer(
        f"🎬 به <b>{settings.shop_name}</b> خوش آمدید!\n\n"
        f"سلام {tg_user.first_name} عزیز 🌹\n\n"
        "از منوی زیر می‌توانید محصولات را مشاهده کنید، "
        "حساب کاربری خود را بررسی کنید یا با پشتیبانی ارتباط بگیرید.",
        reply_markup=main_menu(),
    )
