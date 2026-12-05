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
    Ledger,
    Order,
    Payment,
    Product,
    SavedForm,
    Shop,
    User,
    Wallet,
)
from store import STATUS, ShopError, adjust, audit, check_topup, money, number, review

# label, model, editable fields with their Persian prompts
ENTITIES = {
    "cat": ("دسته‌بندی", Category, {"title": "نام دسته‌بندی"}),
    "prod": (
        "پک",
        Product,
        {
            "title": "نام پک",
            "price_toman": "قیمت پک به تومان",
            "link": "لینک دعوت خصوصی کانال",
            "category_id": "دسته‌بندی",
        },
    ),
    "shop": (
        "تنظیمات فروشگاه",
        Shop,
        {
            "presets": "مبالغ پیشنهادی شارژ (با فاصله جدا کنید)",
            "card": "شماره کارت",
            "owner": "نام صاحب کارت",
            "guide": "راهنمای پرداخت",
            "support": "نام کاربری پشتیبانی تلگرام",
        },
    ),
}
REPORTS = {
    "pay": ("درخواست‌های در انتظار بررسی", Payment),
    "ord": ("سفارش‌ها", Order),
    "usr": ("کاربران", User),
    "log": ("فعالیت مدیران", Audit),
    "payments": ("همه درخواست‌های پرداخت", Payment),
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
    return Screen(
        "مدیریت فروشگاه",
        [
            ("افزودن دسته‌بندی", "edit:cat:0"),
            ("حذف دسته‌بندی", "pick:dropcat:0"),
            ("افزودن پک", "edit:prod:0"),
            ("ویرایش پک", "pick:modify:0"),
            ("فعال و غیرفعال کردن پک", "pick:toggle:0"),
            ("حذف پک", "pick:delcategory:0"),
            ("درخواست‌های در انتظار بررسی", "list:pay:0"),
            ("مدیریت کاربران", "list:usr:0"),
            ("تنظیمات پرداخت", "edit:shop:1"),
            ("دسته‌بندی‌ها", "list:cat:0"),
            ("سفارش‌ها", "list:ord:0"),
            ("همه درخواست‌های پرداخت", "list:payments:0"),
            ("آمار فروش", "stats"),
            ("فعالیت مدیران", "list:log:0"),
        ],
    )


def receipt_text(p, u):
    tg = getattr(u, "telegram_id", None) or u.id
    return (
        f"درخواست #{p.id} · {STATUS[p.status]}\n"
        f"{'خرید محصول · ' + p.title if p.kind == 'direct' else 'شارژ کیف پول'}\n"
        f"{money(p.toman)}\n{u.first_name} · {tg} · {('@' + u.username) if u.username else 'بدون نام کاربری'}\n"
        f"زمان ثبت: {p.submitted_at or p.created_at}"
    )


def decision_buttons(p):
    return [
        ("✅ تأیید", f"run:approve:{p.attempt}:{p.id}"),
        ("❌ رد", f"run:reject:{p.attempt}:{p.id}"),
    ]


def label(k, row):
    if k in ENTITIES:
        return ("● " if row.is_active else "○ ") + row.title
    if k in ("pay", "payments"):
        return f"{row.toman:,} تومان · {STATUS[row.status]}"
    if k == "usr":
        return f"{row.first_name} · {row.telegram_id}"
    if k == "ord":
        return f"{row.title} · {money(row.price)}"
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
            cash = await total(
                func.sum(Payment.toman),
                Payment.status == "approved",
                Payment.kind == "topup",
            )
            users = await total(func.count(User.id))
            return Screen(
                f"کاربران: {users}\nتعداد سفارش: {count}\nفروش: {money(spend)}\nواریز برای شارژ: {money(cash)}"
            )
        if op == "pick":
            action = parts[1]
            offset = int(parts[-1])
            model = Category if action in ("dropcat", "delcategory") else Product
            kind = "cat" if model == Category else "prod"
            q = select(model).where(
                ~select(Archived.item_id)
                .where(Archived.kind == kind, Archived.item_id == model.id)
                .exists()
            )
            if action == "delpack":
                q = q.where(Product.category_id == int(parts[2]))
            rows = (
                await s.scalars(q.order_by(model.id).offset(offset).limit(SIZE + 1))
            ).all()
            destinations = {
                "delcategory": "pick:delpack:{}:0",
                "delpack": "drop:prod:{}",
                "dropcat": "drop:cat:{}",
                "modify": "modify:prod:{}",
                "toggle": "view:prod:{}",
            }
            items = [(r.title, destinations[action].format(r.id)) for r in rows[:SIZE]]
            return Screen(
                ("دسته‌بندی" if model == Category else "پک") + " را انتخاب کنید."
                if rows
                else "فهرست خالی است.",
                items + pagination(rows, offset, path.rsplit(":", 1)[0]),
            )
        if op == "orders":
            uid, offset = map(int, parts[1:])
            rows = (
                await s.scalars(
                    select(Order)
                    .where(Order.user_id == uid)
                    .order_by(Order.id.desc())
                    .offset(offset)
                    .limit(SIZE + 1)
                )
            ).all()
            return Screen(
                "خریدهای کاربر" if rows else "خریدی ثبت نشده است.",
                [
                    (f"#{o.id} {o.title} · {money(o.price)}", f"view:ord:{o.id}")
                    for o in rows[:SIZE]
                ]
                + pagination(rows, offset, f"orders:{uid}"),
            )
        if op == "field":
            _, key, rid = parts
            product = await required(s, Product, int(rid))
            prompt = ENTITIES["prod"][2][key]
            return Screen(
                "ویرایش " + prompt,
                fields={key: prompt},
                values={key: str(getattr(product, key))},
                submit=path,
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
        if op == "modify" and kind == "prod":
            return Screen(
                row.title,
                [
                    (f"تغییر {v}", f"field:{k}:{rid}")
                    for k, v in ENTITIES["prod"][2].items()
                ],
            )
        if op == "drop" and kind == "cat" and await attached(s, rid):
            return Screen(
                "این دسته پک دارد. ابتدا پک‌ها را به دستهٔ دیگری منتقل یا حذف کنید.",
                [("ویرایش پک", "pick:modify:0"), ("حذف پک", "pick:delcategory:0")],
            )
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
                    (
                        "ویرایش",
                        f"modify:prod:{rid}"
                        if kind == "prod"
                        else f"edit:{kind}:{rid}",
                    ),
                    (
                        "غیرفعال‌سازی" if row.is_active else "فعال‌سازی",
                        f"run:{'off' if row.is_active else 'on'}:{kind}:{rid}",
                    ),
                    ("حذف از فروشگاه", f"drop:{kind}:{rid}"),
                ],
            )
        if kind in ("pay", "payments"):
            user = await required(s, User, row.user_id)
            return Screen(
                receipt_text(row, user),
                decision_buttons(row) if row.status == "review" else [],
                photo=row.receipt,
            )
        if kind == "usr":
            if op in ("add", "subtract", "adjust"):
                return Screen(
                    "اصلاح کیف پول",
                    fields={
                        "amount": "مبلغ به تومان",
                        "reason": "دلیل",
                    },
                    submit=f"balance:{op}:{rid}",
                )
            w = await s.get(Wallet, row.telegram_id)
            blocked = await s.get(Block, rid)
            return Screen(
                f"{row.first_name} · {row.telegram_id}\nموجودی: {money(w.balance)}",
                [
                    ("گردش حساب", f"history:{rid}:0"),
                    ("افزایش موجودی", f"add:usr:{rid}"),
                    ("کاهش موجودی", f"subtract:usr:{rid}"),
                    ("تاریخچه خرید", f"orders:{rid}:0"),
                    (
                        "رفع مسدودی" if blocked else "مسدودسازی",
                        f"run:{'unblock' if blocked else 'block'}:usr:{rid}",
                    ),
                ],
            )
        if kind == "ord":
            return Screen(
                f"سفارش #{rid} · {row.title}\nکاربر #{row.user_id} · {money(row.price)}\n"
                + ("تحویل شده" if row.delivered else "در انتظار تحویل"),
                [("ارسال لینک به خریدار", f"run:send:ord:{rid}")],
            )
        return Screen(f"{row.created_at} · {row.actor}\n{row.action}")


async def attached(s, cid):
    return await s.scalar(
        select(Product.id)
        .where(
            Product.category_id == cid,
            ~select(Archived.item_id)
            .where(Archived.kind == "prod", Archived.item_id == Product.id)
            .exists(),
        )
        .limit(1)
    )


async def validated(s, k, raw):
    value = str(raw).strip()
    if k in ("category_id", "price_toman"):
        n = number(value)
        if not 1 <= n <= 2_147_483_647:
            raise ShopError("عدد صحیح مثبت و معتبر وارد کنید.")
        if (
            k == "category_id"
            and not (await required(s, Category, n, lock=True)).is_active
        ):
            raise ShopError("دسته‌بندی فعال انتخاب کنید.")
        return n
    if k == "link" and not re.fullmatch(
        r"https://t\.me/(?:\+|joinchat/)[A-Za-z0-9_-]{1,180}", value
    ):
        raise ShopError(
            "لینک دعوت خصوصی کانال را با https://t.me/+ یا https://t.me/joinchat/ وارد کنید."
        )
    if k == "presets":
        parts = (
            value.split(",") if re.fullmatch(r"\d+(?:,\d+)*", value) else value.split()
        )
        if len(parts) > 8:
            raise ShopError("حداکثر هشت مبلغ پیشنهاد کنید.")
        return ",".join(
            str(n) for n in dict.fromkeys(check_topup(number(x)) for x in parts)
        )
    if k == "card":
        if not re.fullmatch(r"\d{16}", value):
            raise ShopError("شماره کارت باید ۱۶ رقم باشد.")
        return "".join(str(int(d)) for d in value)
    if k == "support":
        value = value.lstrip("@")
        if value and not re.fullmatch(r"[a-zA-Z0-9_]{5,32}", value):
            raise ShopError("نام کاربری نامعتبر است.")
    if k in ("title", "owner") and not value:
        raise ShopError("نام را وارد کنید.")
    if len(value) > {"link": 255, "guide": 500}.get(k, 120):
        raise ShopError("متن بیش از حد طولانی است.")
    return value


async def save(path, data, actor, bot, key):
    parts = path.split(":")
    rid = int(parts[-1])
    if parts[0] == "balance":
        amount = number(data.get("amount", ""))
        if amount <= 0:
            raise ShopError("مبلغ مثبت وارد کنید.")
        await adjust(
            rid,
            -amount if parts[1] == "subtract" else amount,
            data.get("reason", ""),
            actor,
            key,
        )
        return "موجودی ثبت شد."
    if parts[0] == "run" and parts[1] in ("approve", "reject"):
        attempt = 1 if parts[2] == "pay" else int(parts[2])
        tg, p, balance, oid = await review(rid, attempt, parts[1] == "approve")
        msg = f"درخواست #{rid} · {STATUS[p.status]}"
        if balance is not None:
            msg += f"\nموجودی جدید: {money(balance)}"
        if oid:
            await deliver(bot, oid)
        else:
            from keyboards.main_menu import buttons

            kb = (
                buttons([("ارسال مجدد رسید", f"retry:{rid}")])
                if p.status == "rejected"
                else None
            )
            if not await notify(bot, tg, msg, reply_markup=kb):
                msg += "\nاعلان به کاربر نرسید. وضعیت در کیف پول ثبت شده است."
        return msg
    if parts[:2] == ["run", "send"]:
        await deliver(bot, rid, actor=actor)
        return "لینک به خریدار ارسال شد."
    kind = "prod" if parts[0] == "field" else parts[-2]
    try:
        async with transaction() as s:
            if parts[0] in ("edit", "field"):
                form_key = f"{actor}:{key}"
                if await s.get(SavedForm, form_key):
                    return "تغییرات قبلاً ثبت شده است."
                s.add(SavedForm(key=form_key))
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
                    if kind == "cat" and await attached(s, rid):
                        raise ShopError("ابتدا پک‌های دسته را منتقل یا حذف کنید.")
                    row.is_active = False
                    s.add(Archived(kind=kind, item_id=rid))
                elif parts[0] == "run" and parts[1] in ("on", "off") and kind != "shop":
                    row.is_active = parts[1] == "on"
                elif parts[0] in ("edit", "field"):
                    for k in [parts[1]] if parts[0] == "field" else fields:
                        if k not in fields:
                            raise ShopError("فیلد نامعتبر است.")
                        setattr(row, k, await validated(s, k, data.get(k, "")))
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
