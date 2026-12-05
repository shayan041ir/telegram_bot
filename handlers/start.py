from aiogram import F, Router
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from config import settings
from database import SessionLocal, transaction
from keyboards.main_menu import buttons, main_menu
from membership import destination
from models import Unreachable, User, Wallet

router = Router()


async def register(tg):
    for attempt in range(2):
        try:
            async with transaction() as s:
                u = await s.scalar(select(User).where(User.telegram_id == tg.id))
                if not u:
                    u = User(telegram_id=tg.id)
                    s.add(u)
                    await s.flush()
                    s.add(Wallet(telegram_id=tg.id, balance=0))
                u.username, u.first_name, u.last_name = (
                    tg.username,
                    tg.first_name,
                    tg.last_name,
                )
                blocked = await s.get(Unreachable, tg.id)
                if blocked:
                    await s.delete(blocked)
            break
        except IntegrityError:
            if attempt:
                raise


async def welcome(message, state, tg, pid):
    await state.clear()
    await register(tg)
    await message.answer(
        f"{tg.first_name} عزیز، به {settings.shop_name} خوش آمدید. 🎬",
        reply_markup=main_menu(tg.id in settings.admins),
    )

    if pid:
        await message.answer(
            "پک معرفی‌شده در گزارش خرید",
            reply_markup=buttons([("مشاهده محصول", "prod:" + pid)]),
        )


@router.message(CommandStart())
async def start(message: Message, state: FSMContext):
    await welcome(message, state, message.from_user, destination(message.text))


@router.callback_query(F.data.regexp(r"^joined:\d{0,10}$"))
async def joined(c: CallbackQuery, state: FSMContext):
    async with SessionLocal() as s:
        if not await s.scalar(
            select(User.id).where(User.telegram_id == c.from_user.id)
        ):
            await c.answer("ابتدا /start را بزنید.", show_alert=True)
            return
    await c.answer("عضویت تأیید شد.")
    await welcome(c.message, state, c.from_user, c.data.split(":")[1])


@router.message(Command("cancel"))
async def cancel(message: Message, state: FSMContext):
    await state.clear()
    await message.answer(
        "ورود اطلاعات بسته شد.",
        reply_markup=main_menu(message.from_user.id in settings.admins),
    )
