"""Shared, server-validated admin actions for Telegram and the web panel."""

import re
from dataclasses import dataclass, field

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from database import SessionLocal, transaction
from delivery import deliver, notify
from models import (
    Archived,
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
from store import STATUS, ShopError, adjust, audit, review

# label, model, editable fields with their Persian prompts
ENTITIES = {
    "cat": ("دسته‌بندی", Category, {"title": "نام", "description": "توضیح"}),
    "prod": (
        "پک",
        Product,
        {
            "title": "نام",
            "category_id": "شناسه دسته‌بندی",
            "price_coins": "قیمت به سکه",
            "description": "توضیح",
            "photo_file_id": "عکس پک (اختیاری)",
        },
    ),
    "chan": (
        "کانال تحویل",
        Channel,
        {
            "title": "نام کانال",
            "product_id": "شناسه پک",
            "chat_id": "شناسه عددی کانال (-100…)",
        },
    ),
    "pkg": (
        "بسته شارژ",
        CoinPackage,
        {"title": "نام", "coins": "تعداد سکه", "toman": "قیمت به تومان"},
    ),
    "shop": (
        "تنظیمات فروشگاه",
        Shop,
        {
            "card": "شماره کارت",
            "owner": "نام صاحب کارت",
            "guide": "راهنمای پرداخت",
            "support": "نام کاربری پشتیبانی تلگرام",
        },
    ),
}
REPORTS = {
    "pay": ("رسیدهای در انتظار بررسی", Payment),
    "ord": ("سفارش‌ها", Order),
    "usr": ("کاربران", User),
    "log": ("فعالیت مدیران", Audit),
    "payments": ("همه درخواست‌های شارژ", Payment),
}
SIZE = 8


@dataclass
class Screen:
    text: str
    buttons: list = field(default_factory=list)
    fields: dict = field(default_factory=dict)
    values: dict = field(default_factory=dict)
    submit: str = ""
    photo: str | None = None


def home():
    rows = [(v[0], f"list:{k}:0") for k, v in ENTITIES.items() if k != "shop"]
    rows += [("تنظیمات فروشگاه", "edit:shop:1")]
    rows += [(v[0], f"list:{k}:0") for k, v in REPORTS.items()]
    return Screen("مدیریت فروشگاه", rows + [("آمار فروش و شارژ", "stats")])


def label(k, row):
    if k in ENTITIES:
        return ("● " if row.is_active else "○ ") + row.title
    if k in ("pay", "payments"):
        return f"{row.toman:,} تومان · {STATUS[row.status]}"
    if k == "usr":
        return f"{row.first_name} · {row.telegram_id}"
    if k == "ord":
        return f"{row.title} · {row.price} سکه"
    return row.action[:50]


def pagination(rows, offset, path):
    nav = []
    if offset:
        nav.append(("قبلی", f"{path}:{max(0, offset - SIZE)}"))
    if len(rows) > SIZE:
        nav.append(("بعدی", f"{path}:{offset + SIZE}"))
    return nav


async def required(s, model, rid, lock=False):
    row = await s.get(model, rid, with_for_update=lock)
    if not row:
        raise ShopError("رکورد پیدا نشد.")
    return row


async def screen(path):
    parts = path.split(":")
    op = parts[0]
    if op == "home":
        return home()
    async with SessionLocal() as s:
        if op == "stats":

            async def total(expr, *where):
                return await s.scalar(select(expr).where(*where)) or 0

            count = await total(func.count(Order.id))
            spend = await total(func.sum(Order.price))
            cash = await total(func.sum(Payment.toman), Payment.status == "approved")
            credited = await total(
                func.sum(Payment.coins), Payment.status == "approved"
            )
            users = await total(func.count(User.id))
            return Screen(
                f"کاربران: {users}\nسفارش‌ها: {count}\nفروش: {spend:,} سکه\n"
                f"شارژ تأییدشده: {cash:,} تومان معادل {credited:,} سکه"
            )
        if op == "history":
            uid, offset = map(int, parts[1:])
            rows = (
                await s.scalars(
                    select(Ledger)
                    .where(Ledger.user_id == uid)
                    .order_by(Ledger.id.desc())
                    .offset(offset)
                    .limit(SIZE + 1)
                )
            ).all()
            return Screen(
                "\n".join(
                    f"{r.created_at} | {r.delta:+} | {r.note}" for r in rows[:SIZE]
                )
                or "گردش حساب خالی است.",
                pagination(rows, offset, f"history:{uid}"),
            )
        if len(parts) != 3:
            raise ShopError("گزینه نامعتبر است.")
        kind, rid = parts[1], int(parts[2])
        if kind not in ENTITIES and kind not in REPORTS:
            raise ShopError("گزینه نامعتبر است.")
        title, model = (ENTITIES.get(kind) or REPORTS[kind])[:2]
        if op == "list":
            query = select(model)
            if kind in ENTITIES:
                query = query.where(
                    ~select(Archived.item_id)
                    .where(Archived.kind == kind, Archived.item_id == model.id)
                    .exists()
                )
            if kind == "pay":
                query = query.where(Payment.status == "review")
            rows = (
                await s.scalars(
                    query.order_by(model.id.desc()).offset(rid).limit(SIZE + 1)
                )
            ).all()
            buttons = [
                (f"#{r.id} {label(kind, r)}", f"view:{kind}:{r.id}")
                for r in rows[:SIZE]
            ]
            buttons += pagination(rows, rid, f"list:{kind}")
            if kind in ENTITIES:
                buttons.append(("افزودن", f"edit:{kind}:0"))
            return Screen(title if rows else f"{title} — فهرست خالی است.", buttons)
        row = await required(s, model, rid) if rid else None
        if op == "edit" and kind in ENTITIES:
            fields = ENTITIES[kind][2]
            return Screen(
                f"{title} · {'ویرایش' if rid else 'افزودن'}",
                fields=fields,
                values={k: str(getattr(row, k) or "") for k in fields} if row else {},
                submit=path,
            )
        if not row:
            raise ShopError("رکورد پیدا نشد.")
        if op == "drop" and kind in ENTITIES and kind != "shop":
            return Screen(
                "از حذف این مورد از فروشگاه مطمئن هستید؟ سوابق مالی حفظ می‌شوند.",
                [("تأیید حذف", f"run:archive:{kind}:{rid}")],
            )
        if kind in ENTITIES and kind != "shop":
            details = "\n".join(
                f"{v}: {getattr(row, k) or '—'}" for k, v in ENTITIES[kind][2].items()
            )
            return Screen(
                f"#{rid} · {label(kind, row)}\n{details}",
                [
                    ("ویرایش", f"edit:{kind}:{rid}"),
                    (
                        "غیرفعال‌سازی" if row.is_active else "فعال‌سازی",
                        f"run:{'off' if row.is_active else 'on'}:{kind}:{rid}",
                    ),
                    ("حذف از فروشگاه", f"drop:{kind}:{rid}"),
                ],
            )
        if kind in ("pay", "payments"):
            user = await required(s, User, row.user_id)
            if op == "reject":
                return Screen(
                    "رد رسید", fields={"reason": "دلیل رد"}, submit=f"deny:{rid}"
                )
            buttons = (
                [
                    ("تأیید رسید", f"run:approve:pay:{rid}"),
                    ("رد رسید", f"reject:pay:{rid}"),
                ]
                if row.status == "review"
                else []
            )
            return Screen(
                f"درخواست #{rid} · {STATUS[row.status]}\nکاربر: {user.telegram_id} ({user.first_name})\n"
                f"بسته #{row.package_id} · {row.coins:,} سکه · {row.toman:,} تومان\n{row.reason}",
                buttons,
                photo=row.receipt,
            )
        if kind == "usr":
            if op == "adjust":
                return Screen(
                    "اصلاح کیف پول",
                    fields={
                        "amount": "تعداد سکه با علامت مثبت یا منفی",
                        "reason": "دلیل",
                    },
                    submit=f"balance:{rid}",
                )
            blocked = await s.get(Block, rid)
            return Screen(
                f"{row.first_name} · {row.telegram_id}\nموجودی: {row.coin_balance:,} سکه",
                [
                    ("گردش حساب", f"history:{rid}:0"),
                    ("اصلاح موجودی", f"adjust:usr:{rid}"),
                    (
                        "رفع مسدودی" if blocked else "مسدودسازی",
                        f"run:{'unblock' if blocked else 'block'}:usr:{rid}",
                    ),
                ],
            )
        if kind == "ord":
            return Screen(
                f"سفارش #{rid} · {row.title}\nکاربر #{row.user_id} · {row.price:,} سکه\n"
                + ("تحویل شده" if row.delivered else "در انتظار تحویل"),
                [("ارسال لینک به خریدار", f"run:send:ord:{rid}")],
            )
        return Screen(f"{row.created_at} · {row.actor}\n{row.action}")


async def set_fields(s, row, fields, data):
    for k in fields:
        value = data.get(k, "").strip()
        if k in (
            "category_id",
            "product_id",
            "coins",
            "toman",
            "price_coins",
            "chat_id",
        ):
            try:
                value = int(value)
            except ValueError:
                raise ShopError(f"{fields[k]} باید عدد صحیح باشد.")
            if k == "chat_id":
                if not re.fullmatch(r"-100[0-9]{5,15}", str(value)):
                    raise ShopError("شناسه عددی کانال معتبر نیست.")
            elif not 1 <= value <= 2_147_483_647:
                raise ShopError(f"{fields[k]} باید عدد صحیح مثبت باشد.")
            if k in ("category_id", "product_id"):
                await required(
                    s,
                    Category if k == "category_id" else Product,
                    value,
                )
        elif k == "card":
            if not re.fullmatch(r"\d{16}", value):
                raise ShopError("شماره کارت باید ۱۶ رقم باشد.")
            value = "".join(str(int(d)) for d in value)
        elif k == "support":
            value = value.lstrip("@")
            if value and not re.fullmatch(r"[a-zA-Z0-9_]{5,32}", value):
                raise ShopError("نام کاربری پشتیبانی نامعتبر است.")
        elif (k in ("title", "owner") and not value) or len(value) > {
            "description": 1500,
            "guide": 500,
            "photo_file_id": 255,
        }.get(k, 120):
            raise ShopError(f"مقدار «{fields[k]}» خالی یا بیش از حد طولانی است.")
        setattr(row, k, value or None if k == "photo_file_id" else value)


async def save(path, data, actor, bot, key):
    parts = path.split(":")
    rid = int(parts[-1])
    if parts[0] == "balance":
        try:
            amount = int(data.get("amount", ""))
        except ValueError:
            raise ShopError("تعداد سکه باید عدد صحیح باشد.")
        await adjust(rid, amount, data.get("reason", ""), actor, key)
        return "موجودی ثبت شد."
    if parts[0] == "deny" or parts[:2] == ["run", "approve"]:
        tg, p = await review(rid, parts[0] == "run", actor, data.get("reason", ""))
        result = f"درخواست شارژ #{rid}: {STATUS[p.status]}\n" + (
            p.reason or f"{p.coins:,} سکه به کیف پول اضافه شد."
        )
        sent = await notify(bot, tg, result)
        return (
            result
            if sent
            else result + "\nاعلان به کاربر نرسید. وضعیت در حساب او ثبت شد."
        )
    if parts[:2] == ["run", "send"]:
        await deliver(bot, rid, actor=actor)
        return "لینک به خریدار ارسال شد."
    kind = parts[-2]
    try:
        async with transaction() as s:
            if parts[0] == "run" and kind == "usr":
                await required(s, User, rid, lock=True)
                block = await s.get(Block, rid)
                if parts[1] == "block" and not block:
                    s.add(Block(user_id=rid))
                elif parts[1] == "unblock" and block:
                    await s.delete(block)
            elif kind in ENTITIES:
                title, model, fields = ENTITIES[kind]
                row = await required(s, model, rid, lock=True) if rid else model()
                if rid and await s.get(Archived, (kind, rid)):
                    raise ShopError("این مورد قبلاً حذف شده است.")
                if parts[:2] == ["run", "archive"] and kind != "shop":
                    row.is_active = False
                    s.add(Archived(kind=kind, item_id=rid))
                elif parts[0] == "run" and parts[1] in ("on", "off") and kind != "shop":
                    row.is_active = parts[1] == "on"
                elif parts[0] == "edit":
                    await set_fields(s, row, fields, data)
                    s.add(row)
                    await s.flush()
                    rid = row.id
                else:
                    raise ShopError("عملیات نامعتبر است.")
            else:
                raise ShopError("عملیات نامعتبر است.")
            audit(s, actor, f"{path} · #{rid}")
    except IntegrityError as exc:
        raise ShopError("اطلاعات تکراری است یا به رکورد نامعتبر اشاره می‌کند.") from exc
    return "تغییرات ثبت شد."
