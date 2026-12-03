from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from database import transaction
from models import (
    Audit,
    Block,
    Category,
    Channel,
    CoinPackage,
    Ledger,
    Order,
    Payment,
    Product,
    Shop,
    User,
)


class ShopError(ValueError):
    pass


async def customer(s, tg_id):
    user = await s.scalar(
        select(User).where(User.telegram_id == tg_id).with_for_update()
    )
    if not user:
        raise ShopError("ابتدا /start را بزنید.")
    if await s.get(Block, user.id):
        raise ShopError("حساب مسدود است. با پشتیبانی تماس بگیرید.")
    return user


def change_balance(s, user, amount, note, reference):
    balance = user.coin_balance + amount
    if balance < 0:
        raise ShopError("موجودی کافی نیست. از بخش حساب کاربری کیف پول را شارژ کنید.")
    if balance > 2_147_483_647:
        raise ShopError("سقف موجودی حساب رد می‌شود.")
    user.coin_balance = balance
    s.add(Ledger(user_id=user.id, delta=amount, note=note, reference=reference))


def audit(s, actor, action):
    s.add(Audit(actor=str(actor), action=action))


async def request_payment(tg_id, package_id, coins, toman):
    async with transaction() as s:
        u = await customer(s, tg_id)
        old = await s.scalar(
            select(Payment).where(Payment.user_id == u.id, Payment.status == "waiting")
        )
        if old:
            if old.package_id != package_id:
                raise ShopError(
                    f"ابتدا درخواست #{old.id} را در حساب کاربری تکمیل یا لغو کنید."
                )
            return old
        pkg = await s.get(CoinPackage, package_id)
        info = await s.get(Shop, 1)
        if not pkg or not pkg.is_active or (pkg.coins, pkg.toman) != (coins, toman):
            raise ShopError("بسته تغییر کرده است. دوباره آن را انتخاب کنید.")
        if not info.card or not info.owner:
            raise ShopError("اطلاعات کارت هنوز ثبت نشده است.")
        row = Payment(
            user_id=u.id,
            package_id=pkg.id,
            coins=coins,
            toman=toman,
            bank=f"{info.card}\nبه نام {info.owner}\n{info.guide}",
        )
        s.add(row)
        await s.flush()
        return row


async def submit_photo(tg_id, photo):
    try:
        async with transaction() as s:
            u = await customer(s, tg_id)
            row = await s.scalar(
                select(Payment)
                .where(Payment.user_id == u.id, Payment.status == "waiting")
                .with_for_update()
            )
            if not row:
                raise ShopError(
                    "درخواست در انتظار عکس ندارید. ابتدا بسته شارژ را انتخاب کنید."
                )
            row.receipt, row.unique_photo = photo.file_id, photo.file_unique_id
            row.status = "review"
            return row
    except IntegrityError as exc:
        raise ShopError("این تصویر قبلاً ثبت شده است.") from exc


async def review(pid, approve, actor, reason=""):
    async with transaction() as s:
        row = await s.get(Payment, pid, with_for_update=True)
        if not row or row.status != "review":
            raise ShopError("این رسید در صف بررسی نیست.")
        if not approve and not 1 <= len(reason.strip()) <= 300:
            raise ShopError("دلیل رد را در ۱ تا ۳۰۰ نویسه بنویسید.")
        user = await s.get(User, row.user_id, with_for_update=True)
        if approve:
            change_balance(s, user, row.coins, f"شارژ #{pid}", f"payment:{pid}")
        row.status = "approved" if approve else "rejected"
        row.reason = reason.strip()
        audit(s, actor, f"رسید #{pid} — {row.status} {row.reason}")
        return user.telegram_id, row


async def purchase(tg_id, product_id, quote):
    async with transaction() as s:
        u = await customer(s, tg_id)
        old = await s.scalar(
            select(Order).where(Order.user_id == u.id, Order.product_id == product_id)
        )
        if old:
            return old
        p = await s.get(Product, product_id, with_for_update=True)
        if (
            not p
            or not p.is_active
            or not (await s.get(Category, p.category_id)).is_active
        ):
            raise ShopError("پک در دسترس نیست.")
        if p.price_coins != quote or quote <= 0:
            raise ShopError("قیمت تغییر کرده است. صفحهٔ پک را دوباره باز کنید.")
        if not await s.scalar(
            select(Channel.id).where(Channel.product_id == p.id, Channel.is_active)
        ):
            raise ShopError("کانال تحویل این پک هنوز آماده نیست.")
        order = Order(user_id=u.id, product_id=p.id, title=p.title, price=quote)
        s.add(order)
        await s.flush()
        change_balance(s, u, -quote, f"خرید {p.title}", f"order:{order.id}")
        return order


async def adjust(uid, amount, reason, actor, key=None):
    if not amount or abs(amount) > 2_147_483_647 or not 1 <= len(reason.strip()) <= 200:
        raise ShopError("مبلغ غیرصفر و دلیل کوتاه لازم است.")
    async with transaction() as s:
        user = await s.get(User, uid, with_for_update=True)
        if not user:
            raise ShopError("کاربر پیدا نشد.")
        ref = f"adjust:{key or uuid4().hex}"
        if await s.scalar(select(Ledger.id).where(Ledger.reference == ref)):
            return
        change_balance(s, user, amount, reason.strip(), ref)
        audit(s, actor, f"اصلاح موجودی کاربر #{uid}، {amount}، {reason}")


STATUS = {
    "waiting": "منتظر تصویر",
    "review": "در حال بررسی",
    "approved": "تأیید شده",
    "rejected": "رد شده",
    "cancelled": "لغو شده",
}
