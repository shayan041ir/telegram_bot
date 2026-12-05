from uuid import uuid4

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message
from sqlalchemy import select

from config import settings, web_ticket
from database import SessionLocal
from keyboards.main_menu import ADMIN, buttons
from management import ENTITIES, SIZE, save, screen, validated
from models import Category, Product
from store import ShopError

router = Router()
router.message.filter(F.from_user.id.in_(settings.admins))
router.callback_query.filter(F.from_user.id.in_(settings.admins))


class Form(StatesGroup):
    editing = State()


def controls(d):
    return [("⬅️ بازگشت", f"f:{d['key']}:back"), ("❌ لغو عملیات", "a:home")]


async def ask(m, d, offset=0):
    field = d["keys"][d["step"]]
    nav = controls(d)
    if field == "category_id":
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
        choices = [(r.title, f"f:{d['key']}:cat:{r.id}") for r in rows[:SIZE]]
        if offset:
            choices.append(("قبلی", f"f:{d['key']}:page:{max(0, offset - SIZE)}"))
        if len(rows) > SIZE:
            choices.append(("بعدی", f"f:{d['key']}:page:{offset + SIZE}"))
        await m.answer(
            "دسته‌بندی پک را انتخاب کنید." if rows else "ابتدا یک دسته‌بندی فعال بسازید.",
            reply_markup=buttons(choices + nav),
        )
        return
    current = d["values"].get(field, "")
    if current:
        nav.insert(0, ("حفظ مقدار فعلی", f"f:{d['key']}:keep"))
    if field in ("guide", "support", "presets") and not current:
        nav.insert(0, ("رد کردن", f"f:{d['key']}:keep"))
    await m.answer(
        d["fields"][field]
        + (f"\nمقدار فعلی: {current}" if current else "")
        + "\nمقدار را وارد کنید.",
        reply_markup=buttons(nav),
    )


async def render(m, state, path):
    await state.clear()
    page = await screen(path)
    if page.fields:
        d = dict(
            keys=list(page.fields),
            fields=page.fields,
            values=page.values,
            step=0,
            submit=page.submit,
            key=uuid4().hex[:16],
        )
        await state.set_state(Form.editing)
        await state.set_data(d)
        await ask(m, d)
        return
    rows = list(page.buttons)
    if path == "home" and len(settings.web_password) >= 16:
        rows.append(("ورود به پنل وب", "ticket"))
    if path != "home":
        rows.append(("بازگشت به مدیریت", "home"))
    actions = [(t, "a:" + v) for t, v in rows]
    if path == "home":
        from handlers.operations import MENU

        actions.extend((t, "x:" + v) for t, v in MENU)
    kb = buttons(actions)
    if page.photo:
        await m.answer_photo(page.photo, caption=page.text[:1000], reply_markup=kb)
    else:
        await m.answer(page.text[:4000], reply_markup=kb)


@router.message(F.text == ADMIN)
@router.message(Command("admin", "addproduct", "addcategory"))
async def panel(m: Message, state: FSMContext):
    await render(
        m,
        state,
        {"/addproduct": "edit:prod:0", "/addcategory": "edit:cat:0"}.get(
            m.text, "home"
        ),
    )


@router.callback_query(F.data.startswith("a:"))
async def click(c: CallbackQuery, state: FSMContext):
    await c.answer()
    path = c.data[2:]
    if path == "ticket" and len(settings.web_password) >= 16:
        await c.message.answer(
            f"نام کاربری: {c.from_user.id}\nرمز ورود یک‌ساعته:\n{web_ticket(c.from_user.id)}"
        )
    elif path.startswith("run:"):
        await state.clear()
        result = await save(path, {}, c.from_user.id, c.bot, c.id)
        await c.message.answer(
            result,
            reply_markup=buttons(
                [
                    ("درخواست‌های در انتظار بررسی", "a:list:pay:0"),
                    ("منوی مدیریت", "a:home"),
                ]
            ),
        )
    else:
        await render(c.message, state, path)


async def advance(m, state, d, value):
    k = d["keys"][d["step"]]
    async with SessionLocal() as s:
        if k not in ("amount", "reason"):
            value = await validated(s, k, value)
    d["values"][k] = str(value)
    d["step"] += 1
    await state.set_data(d)
    if d["step"] < len(d["keys"]):
        await ask(m, d)
        return
    fields = d["fields"]
    values = dict(d["values"])
    if d["submit"].startswith("field:"):
        async with SessionLocal() as s:
            p = await s.get(Product, int(d["submit"].split(":")[-1]))
            fields = ENTITIES["prod"][2]
            values = {k: values.get(k, getattr(p, k)) for k in fields}
    if "category_id" in values:
        async with SessionLocal() as s:
            cat = await s.get(Category, int(values["category_id"]))
            values["category_id"] = cat.title
    lines = [f"{label}: {values.get(k, '')}" for k, label in fields.items()]
    is_product = d["submit"].startswith(("edit:prod", "field:"))
    if is_product:
        lines.append("با تأیید، داشتن مجوز توزیع محتوای این پک را تأیید می‌کنید.")
    await m.answer(
        "خلاصه اطلاعات\n" + "\n".join(lines),
        reply_markup=buttons(
            [
                (
                    "✅ تأیید و ثبت پک" if is_product else "✅ تأیید و ثبت",
                    f"f:{d['key']}:confirm",
                )
            ]
            + controls(d)
        ),
    )


@router.callback_query(F.data.startswith("f:"))
async def form_click(c: CallbackQuery, state: FSMContext):
    await c.answer()
    d = await state.get_data()
    parts = c.data.split(":")
    if d.get("key") != parts[1]:
        raise ShopError("این فرم بسته شده است. دوباره از پنل انتخاب کنید.")
    action = parts[2]
    if action == "back":
        if not d["step"]:
            await render(c.message, state, "home")
        else:
            d["step"] -= 1
            await state.set_data(d)
            await ask(c.message, d)
    elif action == "confirm" and d["step"] == len(d["keys"]):
        result = await save(d["submit"], d["values"], c.from_user.id, c.bot, d["key"])
        await state.clear()
        await c.message.answer(
            result, reply_markup=buttons([("بازگشت به مدیریت", "a:home")])
        )
    elif d["step"] < len(d["keys"]):
        k = d["keys"][d["step"]]
        if action == "page" and k == "category_id":
            await ask(c.message, d, int(parts[3]))
        elif action == "cat" and k == "category_id":
            await advance(c.message, state, d, parts[3])
        elif action == "keep":
            await advance(c.message, state, d, d["values"].get(k, ""))


@router.message(Form.editing)
async def edit(m: Message, state: FSMContext):
    d = await state.get_data()
    if (
        d["step"] >= len(d["keys"])
        or d["keys"][d["step"]] == "category_id"
        or not m.text
    ):
        await m.answer("از دکمه‌های همین فرم استفاده کنید.")
        return
    await advance(m, state, d, m.text)
