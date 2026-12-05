import logging

from aiogram import F, Router
from aiogram.exceptions import TelegramAPIError
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message
from sqlalchemy import select

from config import settings
from database import SessionLocal, transaction
from delivery import deliver
from keyboards.main_menu import ACCOUNT, GUIDE, HISTORY, SUPPORT, buttons
from management import SIZE, decision_buttons, pagination, receipt_text
from models import Ledger, Order, Payment, Shop, Wallet
from store import (
    STATUS,
    ShopError,
    customer,
    money,
    number,
    request_payment,
    retry,
    submit_photo,
)

router = Router()


class Topup(StatesGroup):
    amount = State()


@router.message(F.text == GUIDE)
async def guide(m: Message, state: FSMContext):
    await state.clear()
    await m.answer(
        "از فروشگاه یک دسته و پک را انتخاب کنید. با کیف پول یا کارت‌به‌کارت بپردازید. برای کارت‌به‌کارت عکس رسید را همین‌جا بفرستید. بعد از تأیید، لینک در تاریخچه خریدها در دسترس است. از بخش کیف پول هم می‌توانید موجودی را افزایش دهید."
    )


@router.message(F.text == SUPPORT)
async def support(m: Message, state: FSMContext):
    await state.clear()
    from communications import support_reply

    await support_reply(m)


async def overview(m, tg):
    async with SessionLocal() as s:
        u = await customer(s, tg, False)
        w = await s.get(Wallet, tg)
    await m.answer(
        f"کیف پول {u.first_name}\nموجودی فعلی: {money(w.balance)}",
        reply_markup=buttons(
            [
                ("افزایش موجودی", "topup"),
                ("تاریخچه تراکنش‌ها", "wallet:txn:0"),
                ("تاریخچه خریدها", "wallet:ord:0"),
                ("درخواست‌های شارژ من", "wallet:pay:0"),
                ("درخواست‌های خرید کارت‌به‌کارت", "wallet:card:0"),
            ]
        ),
    )


@router.message(F.text == ACCOUNT)
async def account(m: Message, state: FSMContext):
    await state.clear()
    await overview(m, m.from_user.id)


@router.callback_query(F.data == "overview")
async def wallet_home(c: CallbackQuery, state: FSMContext):
    await state.clear()
    await c.answer()
    await overview(c.message, c.from_user.id)


async def history(m, tg, kind, offset):
    model = {"ord": Order, "txn": Ledger, "pay": Payment, "card": Payment}[kind]
    async with SessionLocal() as s:
        u = await customer(s, tg, False)
        q = select(model).where(model.user_id == u.id)
        if model == Payment:
            q = q.where(Payment.kind == ("direct" if kind == "card" else "topup"))
        rows = (
            await s.scalars(q.order_by(model.id.desc()).offset(offset).limit(SIZE + 1))
        ).all()
    lines = [
        {
            "ord": "تاریخچه خریدها",
            "txn": "گردش کیف پول",
            "pay": "درخواست‌های شارژ من",
            "card": "خریدهای کارت‌به‌کارت",
        }[kind]
    ]
    items = []
    for r in rows[:SIZE]:
        if kind == "ord":
            lines.append(
                f"#{r.id} · {r.title} · {money(r.price)} · {r.created_at:%Y-%m-%d} · پرداخت‌شده"
            )
            items.append((f"📥 دریافت مجدد لینک · #{r.id}", f"link:{r.id}"))
        elif kind == "txn":
            lines.append(
                f"{r.created_at:%Y-%m-%d} · {money(r.delta)} · {r.note} · ثبت‌شده"
            )
        else:
            lines.append(
                f"#{r.id} · {r.title or 'شارژ'} · {money(r.toman)} · {STATUS[r.status]}"
            )
            if r.status == "waiting":
                items.extend(
                    [
                        (f"واریز #{r.id}", f"bill:{r.id}"),
                        (f"لغو #{r.id}", f"void:{r.id}"),
                    ]
                )
            if r.status == "rejected":
                items.append((f"ارسال مجدد رسید #{r.id}", f"retry:{r.id}"))
    if not rows:
        lines.append("هنوز موردی ثبت نشده است.")
    await m.answer(
        "\n".join(lines),
        reply_markup=buttons(
            items
            + pagination(rows, offset, f"wallet:{kind}")
            + [("بازگشت به کیف پول", "overview")]
        ),
    )


@router.message(F.text == HISTORY)
async def purchases(m: Message, state: FSMContext):
    await state.clear()
    await history(m, m.from_user.id, "ord", 0)


@router.callback_query(F.data.startswith("wallet:"))
async def wallet(c: CallbackQuery, state: FSMContext):
    await state.clear()
    await c.answer()
    _, kind, raw = c.data.split(":")
    if kind == "pkg":
        await presets(c.message)
    else:
        await history(c.message, c.from_user.id, kind, int(raw))


async def presets(m):
    async with SessionLocal() as s:
        info = await s.get(Shop, 1)
    items = [(money(int(n)), f"amount:{n}") for n in info.presets.split(",") if n]
    await m.answer(
        "مبلغ افزایش موجودی را انتخاب کنید.",
        reply_markup=buttons(
            items + [("مبلغ دلخواه", "custom"), ("بازگشت", "overview")]
        ),
    )


@router.callback_query(F.data == "topup")
async def topup(c: CallbackQuery, state: FSMContext):
    await state.clear()
    await c.answer()
    await presets(c.message)


@router.callback_query(F.data == "custom")
async def custom(c: CallbackQuery, state: FSMContext):
    await c.answer()
    await state.set_state(Topup.amount)
    await c.message.answer(
        "مبلغ را از ۵۰٬۰۰۰ تا ۱۰٬۰۰۰٬۰۰۰ تومان وارد کنید.",
        reply_markup=buttons([("بازگشت", "topup"), ("لغو", "overview")]),
    )


async def invoice(m, p):
    await m.answer(
        f"💳 درخواست #{p.id} · {p.title or 'شارژ کیف پول'}\nمبلغ دقیق: {money(p.toman)}\n{p.bank}\nپس از واریز تصویر رسید را همین‌جا ارسال کنید.",
        reply_markup=buttons([("لغو درخواست", f"void:{p.id}"), ("بازگشت", "overview")]),
    )


@router.message(Topup.amount, F.text)
async def entered(m: Message, state: FSMContext):
    p = await request_payment(m.from_user.id, number(m.text))
    await state.clear()
    await invoice(m, p)


@router.callback_query(F.data.startswith("amount:") | F.data.startswith("direct:"))
async def charge(c: CallbackQuery, state: FSMContext):
    await state.clear()
    parts = c.data.split(":")
    p = await request_payment(
        c.from_user.id, int(parts[-1]), int(parts[1]) if parts[0] == "direct" else None
    )
    await c.answer()
    await invoice(c.message, p)


@router.callback_query(F.data.startswith("retry:"))
async def resubmit(c: CallbackQuery):
    p = await retry(c.from_user.id, int(c.data.split(":")[1]))
    await c.answer()
    await invoice(c.message, p)


@router.callback_query(F.data.startswith("bill:") | F.data.startswith("void:"))
async def pending(c: CallbackQuery):
    op, rid = c.data.split(":")
    async with transaction() as s:
        u = await customer(s, c.from_user.id, False)
        p = await s.get(Payment, int(rid), with_for_update=True)
        if not p or p.user_id != u.id or p.status != "waiting":
            raise ShopError("درخواست در انتظار عکس نیست.")
        if op == "void":
            p.status = "cancelled"
    await c.answer()
    if op == "bill":
        await invoice(c.message, p)
    else:
        await c.message.answer(
            "درخواست لغو شد.", reply_markup=buttons([("بازگشت", "overview")])
        )


@router.callback_query(F.data.startswith("link:"))
async def resend(c: CallbackQuery):
    await c.answer()
    await deliver(c.bot, int(c.data.split(":")[1]), c.from_user.id)


@router.message(F.photo)
async def receive(m: Message, state: FSMContext):
    p = await submit_photo(m.from_user.id, m.photo[-1])
    await state.clear()
    for admin in settings.admins:
        try:
            await m.bot.send_photo(
                admin,
                p.receipt,
                caption=receipt_text(p, m.from_user),
                reply_markup=buttons(
                    [(t, "a:" + path) for t, path in decision_buttons(p)]
                ),
            )
        except TelegramAPIError as exc:
            logging.warning(
                "Receipt %s notification unavailable for %s (%s)",
                p.id,
                admin,
                type(exc).__name__,
            )
    await m.answer(f"رسید درخواست #{p.id} ثبت شد و در انتظار تأیید مدیر است.")


@router.message()
async def fallback(m: Message):
    await m.answer("از منوی فروشگاه انتخاب کنید یا /start را بزنید.")
