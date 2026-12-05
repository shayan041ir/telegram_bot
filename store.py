import re
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from database import transaction
from models import (
    Audit,
    Block,
    Category,
    Ledger,
    Order,
    Payment,
    Product,
    Receipt,
    Shop,
    User,
    Wallet,
)

MINIMUM, MAXIMUM = 50_000, 10_000_000
DONE = "این درخواست قبلاً بررسی و تعیین تکلیف شده است."
STATUS = {
    "waiting": "منتظر تصویر",
    "review": "در انتظار بررسی",
    "approved": "تأییدشده",
    "rejected": "ردشده",
    "cancelled": "لغوشده",
}


class ShopError(ValueError):
    pass


class Insufficient(ShopError):
    pass


def number(raw):
    raw = str(raw).strip()
    if not re.fullmatch(r"[+-]?(?:\d+|\d{1,3}(?:[,٬]\d{3})+)", raw) or len(raw) > 24:
        raise ShopError("مبلغ را به تومان و با عدد صحیح وارد کنید.")
    return int(raw.replace(",", "").replace("٬", ""))


def money(n):
    return f"{n:,}".translate(str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")) + " تومان"


def check_topup(n):
    if not MINIMUM <= n <= MAXIMUM:
        raise ShopError("مبلغ شارژ باید بین ۵۰٬۰۰۰ تا ۱۰٬۰۰۰٬۰۰۰ تومان باشد.")
    return n


async def customer(s, tg_id, spending=True):
    u = await s.scalar(select(User).where(User.telegram_id == tg_id).with_for_update())
    if not u:
        raise ShopError("ابتدا /start را بزنید.")
    if spending and await s.get(Block, u.id):
        raise ShopError("حساب مسدود است. با پشتیبانی تماس بگیرید.")
    return u


def audit(s, actor, action):
    s.add(Audit(actor=str(actor), action=action))


async def change_balance(s, u, amount, note, ref):
    w = await s.get(Wallet, u.telegram_id, with_for_update=True)
    if w.balance + amount < 0:
        raise Insufficient("موجودی برای این خرید کافی نیست.")
    if w.balance + amount > 9_000_000_000_000_000:
        raise ShopError("موجودی از سقف حساب بیشتر می‌شود.")
    w.balance += amount
    s.add(Ledger(user_id=u.id, delta=amount, note=note, reference=ref))
    return w.balance


async def offer(s, pid, amount):
    p = await s.get(Product, pid, with_for_update=True)
    cat = await s.get(Category, p.category_id, with_for_update=True) if p else None
    if not cat or not cat.is_active or not p.is_active or not p.link:
        raise ShopError("این پک در دسترس نیست.")
    if amount != p.price_toman or amount <= 0:
        raise ShopError("قیمت تغییر کرده است. پک را دوباره انتخاب کنید.")
    return dict(product_id=p.id, title=p.title, category=cat.title, link=p.link)


async def existing(s, uid, pid):
    return await s.scalar(
        select(Order).where(Order.user_id == uid, Order.product_id == pid)
    )


async def outstanding(s, uid, pid):
    return await s.scalar(
        select(Payment).where(
            Payment.user_id == uid,
            Payment.product_id == pid,
            Payment.status.in_(("waiting", "review")),
        )
    )


async def request_payment(tg_id, amount, pid=None):
    async with transaction() as s:
        u = await customer(s, tg_id)
        details = {}
        if pid:
            if await existing(s, u.id, pid):
                raise ShopError("این پک را قبلاً خریده‌اید. لینک در تاریخچه خریدهاست.")
            details = await offer(s, pid, amount)
            previous = await outstanding(s, u.id, pid)
            if previous and previous.status == "review":
                raise ShopError("رسید همین پک در انتظار بررسی است.")
        else:
            check_topup(amount)
        old = await s.scalar(
            select(Payment).where(Payment.user_id == u.id, Payment.status == "waiting")
        )
        if old:
            if old.product_id == pid and old.toman == amount:
                return old
            raise ShopError(
                f"ابتدا درخواست #{old.id} را در کیف پول ← درخواست‌های پرداخت تکمیل یا لغو کنید."
            )
        info = await s.get(Shop, 1)
        if not info.card or not info.owner:
            raise ShopError("اطلاعات واریز هنوز ثبت نشده است.")
        p = Payment(
            user_id=u.id,
            toman=amount,
            credit=None if pid else amount,
            kind="direct" if pid else "topup",
            bank=f"{info.card}\nبه نام {info.owner}\n{info.guide}",
            **details,
        )
        s.add(p)
        await s.flush()
        return p


async def retry(tg_id, rid):
    async with transaction() as s:
        u = await customer(s, tg_id)
        p = await s.get(Payment, rid, with_for_update=True)
        if not p or p.user_id != u.id or p.status != "rejected":
            raise ShopError("درخواست قابل ارسال مجدد نیست.")
        if await s.scalar(
            select(Payment.id).where(
                Payment.user_id == u.id, Payment.status == "waiting"
            )
        ):
            raise ShopError("ابتدا درخواست منتظر تصویر را تکمیل یا لغو کنید.")
        if p.product_id and (
            await existing(s, u.id, p.product_id)
            or await outstanding(s, u.id, p.product_id)
        ):
            raise ShopError("برای همین پک سفارش یا درخواست دیگری ثبت شده است.")
        p.attempt += 1
        p.status, p.receipt, p.unique_photo, p.reason = "waiting", None, None, ""
        return p


async def submit_photo(tg_id, photo):
    from datetime import datetime, timezone

    try:
        async with transaction() as s:
            u = await customer(s, tg_id, spending=False)
            p = await s.scalar(
                select(Payment)
                .where(Payment.user_id == u.id, Payment.status == "waiting")
                .with_for_update()
            )
            if not p:
                raise ShopError("ابتدا یک درخواست پرداخت بسازید.")
            s.add(
                Receipt(
                    payment_id=p.id,
                    attempt=p.attempt,
                    file_id=photo.file_id,
                    photo_key=photo.file_unique_id,
                )
            )
            p.receipt, p.unique_photo, p.status = (
                photo.file_id,
                photo.file_unique_id,
                "review",
            )
            p.submitted_at = datetime.now(timezone.utc).replace(tzinfo=None)
            return p
    except IntegrityError as exc:
        raise ShopError("این تصویر قبلاً ثبت شده است.") from exc


async def make_order(s, uid, pid, title, category, link, amount, method):
    o = Order(
        user_id=uid,
        product_id=pid,
        title=title,
        category=category,
        links=link,
        price=amount,
        method=method,
    )
    s.add(o)
    await s.flush()
    from communications import record_sale

    await record_sale(s, o)
    return o


async def review(rid, attempt, approve):
    async with transaction() as s:
        # All money paths lock the user first, then their payment or wallet.
        uid = await s.scalar(select(Payment.user_id).where(Payment.id == rid))
        if uid is None:
            raise ShopError(DONE)
        u = await s.get(User, uid, with_for_update=True)
        p = await s.get(Payment, rid, with_for_update=True)
        if p.status != "review" or p.attempt != attempt:
            raise ShopError(DONE)
        balance = oid = None
        if approve and p.kind == "direct":
            order = await make_order(
                s, uid, p.product_id, p.title, p.category, p.link, p.toman, "card"
            )
            oid = order.id
        elif approve:
            balance = await change_balance(
                s, u, p.credit, f"شارژ #{rid}", f"payment:{rid}"
            )
        p.status = "approved" if approve else "rejected"
        return u.telegram_id, p, balance, oid


async def purchase(tg_id, pid, quote):
    async with transaction() as s:
        u = await customer(s, tg_id)
        old = await existing(s, u.id, pid)
        if old:
            return old
        if await outstanding(s, u.id, pid):
            raise ShopError(
                "برای همین پک درخواست کارت‌به‌کارت باز دارید. وضعیت را در کیف پول ببینید."
            )
        d = await offer(s, pid, quote)
        o = await make_order(
            s, u.id, pid, d["title"], d["category"], d["link"], quote, "wallet"
        )
        await change_balance(s, u, -quote, f"خرید {o.title}", f"order:{o.id}")
        return o


async def adjust(uid, amount, reason, actor, key=None):
    if not amount or abs(amount) > 2_147_483_647 or not 1 <= len(reason.strip()) <= 200:
        raise ShopError("مبلغ معتبر و علت تغییر را وارد کنید.")
    async with transaction() as s:
        u = await s.get(User, uid, with_for_update=True)
        if not u:
            raise ShopError("کاربر پیدا نشد.")
        ref = f"adjust:{key or uuid4().hex}"
        if not await s.scalar(select(Ledger.id).where(Ledger.reference == ref)):
            await change_balance(s, u, amount, reason, ref)
            audit(s, actor, f"اصلاح کیف پول #{uid}، {amount}، {reason}")
