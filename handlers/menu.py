from aiogram import F, Router
from aiogram.exceptions import TelegramAPIError
from aiogram.types import CallbackQuery, Message
from sqlalchemy import select

from config import settings
from database import SessionLocal, transaction
from delivery import deliver
from keyboards.main_menu import ACCOUNT, SUPPORT, buttons
from management import SIZE, pagination
from models import CoinPackage, Ledger, Order, Payment, Shop
from store import STATUS, ShopError, customer, request_payment, submit_photo

router = Router()


@router.message(F.text == SUPPORT)
async def support(m: Message):
    async with SessionLocal() as s:
        info = await s.get(Shop, 1)
    await m.answer(
        f"پشتیبانی فروشگاه: @{info.support}"
        if info.support
        else "نام کاربری پشتیبانی هنوز ثبت نشده است."
    )


@router.message(F.text == ACCOUNT)
async def account(m: Message):
    async with SessionLocal() as s:
        u = await customer(s, m.from_user.id)
    await m.answer(
        f"حساب {u.first_name}\nشناسه: {u.telegram_id}\nموجودی: {u.coin_balance:,} سکه",
        reply_markup=buttons(
            [
                ("شارژ کیف پول", "wallet:pkg:0"),
                ("درخواست‌های شارژ", "wallet:pay:0"),
                ("پک‌های من", "wallet:ord:0"),
                ("گردش کیف پول", "wallet:txn:0"),
            ]
        ),
    )


@router.callback_query(F.data.startswith("wallet:"))
async def wallet(c: CallbackQuery):
    _, kind, raw = c.data.split(":")
    offset = int(raw)
    model = {"pkg": CoinPackage, "pay": Payment, "ord": Order, "txn": Ledger}[kind]
    async with SessionLocal() as s:
        u = await customer(s, c.from_user.id)
        clause = CoinPackage.is_active if kind == "pkg" else model.user_id == u.id
        rows = (
            await s.scalars(
                select(model)
                .where(clause)
                .order_by(model.id.desc())
                .offset(offset)
                .limit(SIZE + 1)
            )
        ).all()
    items = []
    lines = [
        {
            "pkg": "انتخاب بسته شارژ",
            "pay": "درخواست‌های شارژ",
            "ord": "خریدهای من",
            "txn": "گردش کیف پول",
        }[kind]
    ]
    for r in rows[:SIZE]:
        if kind == "pkg":
            items.append(
                (
                    f"{r.title} · {r.coins:,} سکه · {r.toman:,} تومان",
                    f"charge:{r.id}:{r.coins}:{r.toman}",
                )
            )
        elif kind == "pay":
            lines.append(
                f"#{r.id} · {r.coins:,} سکه · {r.toman:,} تومان · {STATUS[r.status]} {r.reason}"
            )
            if r.status == "waiting":
                items += [
                    ("اطلاعات واریز", f"bill:{r.id}"),
                    ("لغو درخواست", f"void:{r.id}"),
                ]
        elif kind == "ord":
            items.append((f"دریافت لینک · {r.title} (#{r.id})", f"link:{r.id}"))
        else:
            lines.append(f"{r.created_at:%Y-%m-%d} · {r.delta:+} سکه · {r.note}")
    if not rows:
        lines.append("هنوز موردی ثبت نشده است.")
    await c.answer()
    await c.message.answer(
        "\n".join(lines),
        reply_markup=buttons(items + pagination(rows, offset, f"wallet:{kind}")),
    )


async def invoice(m, p):
    await m.answer(
        f"💳 کارت‌به‌کارت · درخواست #{p.id}\nمبلغ: {p.toman:,} تومان\n{p.bank}\n"
        f"تصویر رسید را همین‌جا بفرستید. پس از تأیید مدیر {p.coins:,} سکه اضافه می‌شود.",
        reply_markup=buttons([("لغو درخواست", f"void:{p.id}")]),
    )


@router.callback_query(F.data.startswith("charge:"))
async def charge(c: CallbackQuery):
    p = await request_payment(c.from_user.id, *map(int, c.data.split(":")[1:]))
    await c.answer()
    await invoice(c.message, p)


@router.callback_query(F.data.startswith("bill:") | F.data.startswith("void:"))
async def pending(c: CallbackQuery):
    op, rid = c.data.split(":")
    async with transaction() as s:
        u = await customer(s, c.from_user.id)
        p = await s.get(Payment, int(rid), with_for_update=True)
        if not p or p.user_id != u.id or p.status != "waiting":
            raise ShopError("درخواست در انتظار تصویر نیست.")
        if op == "void":
            p.status = "cancelled"
    await c.answer()
    if op == "void":
        await c.message.answer("درخواست لغو شد.")
    else:
        await invoice(c.message, p)


@router.callback_query(F.data.startswith("link:"))
async def resend(c: CallbackQuery):
    await c.answer()
    await deliver(c.bot, int(c.data.split(":")[1]), c.from_user.id)


@router.message(F.photo)
async def receive(m: Message):
    p = await submit_photo(m.from_user.id, m.photo[-1])
    await m.answer(f"تصویر درخواست #{p.id} برای بررسی ثبت شد.")
    for admin in settings.admins:
        try:
            await m.bot.send_photo(
                admin,
                p.receipt,
                caption=f"رسید #{p.id} · کاربر {m.from_user.id}\n"
                f"{p.toman:,} تومان · {p.coins:,} سکه",
                reply_markup=buttons(
                    [
                        ("تأیید", f"a:run:approve:pay:{p.id}"),
                        ("رد با ذکر دلیل", f"a:reject:pay:{p.id}"),
                    ]
                ),
            )
        except TelegramAPIError:
            continue  # The receipt remains in the persistent review queue.


@router.message()
async def fallback(m: Message):
    await m.answer("از منوی فروشگاه انتخاب کنید یا /start را بزنید.")
