from aiogram import F, Router
from aiogram.types import CallbackQuery, Message
from sqlalchemy import select

from database import SessionLocal
from delivery import deliver
from keyboards.main_menu import CATALOG, buttons
from management import SIZE, pagination
from models import Category, Product
from store import Insufficient, ShopError, money, purchase

router = Router()


async def catalog(m, offset=0):
    async with SessionLocal() as s:
        rows = (
            await s.scalars(
                select(Category)
                .where(Category.is_active)
                .order_by(Category.id)
                .offset(offset)
                .limit(SIZE + 1)
            )
        ).all()
    items = [(r.title, f"cat:{r.id}:0") for r in rows[:SIZE]] + pagination(
        rows, offset, "catalog"
    )
    await m.answer(
        "دسته‌بندی پک‌های فیلم" if rows else "هنوز دسته‌بندی فعالی ثبت نشده است.",
        reply_markup=buttons(items),
    )


@router.message(F.text == CATALOG)
async def browse(m: Message):
    await catalog(m)


@router.callback_query(F.data.startswith("catalog"))
async def back(c: CallbackQuery):
    await c.answer()
    await catalog(c.message, int(c.data.split(":")[-1]) if ":" in c.data else 0)


@router.callback_query(F.data.startswith("cat:"))
async def products(c: CallbackQuery):
    parts = c.data.split(":")
    cid = int(parts[1])
    offset = int(parts[2]) if len(parts) > 2 else 0
    async with SessionLocal() as s:
        category = await s.get(Category, cid)
        if not category or not category.is_active:
            raise ShopError("دسته‌بندی در دسترس نیست.")
        rows = (
            await s.scalars(
                select(Product)
                .where(
                    Product.category_id == cid, Product.is_active, Product.link != ""
                )
                .order_by(Product.id)
                .offset(offset)
                .limit(SIZE + 1)
            )
        ).all()
    items = [
        (f"🎬 {p.title} | {money(p.price_toman)}", f"prod:{p.id}") for p in rows[:SIZE]
    ]
    items += pagination(rows, offset, f"cat:{cid}") + [("دسته‌بندی‌ها", "catalog")]
    await c.answer()
    await c.message.answer(
        category.title if rows else "این دسته هنوز پکی ندارد.",
        reply_markup=buttons(items),
    )


@router.callback_query(F.data.startswith("prod:"))
async def detail(c: CallbackQuery):
    async with SessionLocal() as s:
        p = await s.get(Product, int(c.data.split(":")[1]))
        if (
            not p
            or not p.link
            or not p.is_active
            or not (await s.get(Category, p.category_id)).is_active
        ):
            raise ShopError("پک در دسترس نیست.")
    await c.answer()
    if p.photo_file_id:
        await c.message.answer_photo(p.photo_file_id)
    await c.message.answer(
        f"{p.title}\n\n{p.description[:3200]}\n\nقیمت: {money(p.price_toman)}",
        reply_markup=buttons(
            [
                ("پرداخت با موجودی کیف پول", f"buy:{p.id}:{p.price_toman}"),
                ("پرداخت با کارت به کارت", f"direct:{p.id}:{p.price_toman}"),
                ("بازگشت", f"cat:{p.category_id}:0"),
            ]
        ),
    )


@router.callback_query(F.data.startswith("buy:"))
async def buy(c: CallbackQuery):
    _, pid, quote = c.data.split(":")
    try:
        order = await purchase(c.from_user.id, int(pid), int(quote))
    except Insufficient as exc:
        await c.answer()
        await c.message.answer(
            str(exc), reply_markup=buttons([("افزایش موجودی", "topup")])
        )
        return
    await c.answer()
    await c.message.answer(f"سفارش #{order.id} در خریدهای شما ثبت شده است.")
    await deliver(c.bot, order.id, c.from_user.id)
