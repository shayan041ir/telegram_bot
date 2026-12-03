from uuid import uuid4

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message

from config import settings
from keyboards.main_menu import ADMIN, buttons
from management import save, screen
from store import ShopError

router = Router()
router.message.filter(F.from_user.id.in_(settings.admins))
router.callback_query.filter(F.from_user.id.in_(settings.admins))


class Form(StatesGroup):
    editing = State()


async def ask(m, data):
    k = data["keys"][data["step"]]
    current = data["values"].get(k)
    await m.answer(
        data["fields"][k]
        + (f"\nمقدار فعلی: {current}" if current else "")
        + "\nبرای حفظ مقدار فعلی یا رد کردن فیلد اختیاری /skip را بزنید. برای خروج /cancel"
    )


async def render(m, state, path):
    await state.clear()
    page = await screen(path)
    if page.fields:
        data = dict(
            keys=list(page.fields),
            fields=page.fields,
            values=page.values,
            step=0,
            submit=page.submit,
            key=uuid4().hex,
        )
        await state.set_state(Form.editing)
        await state.set_data(data)
        await m.answer(page.text)
        await ask(m, data)
    else:
        rows = page.buttons + ([("منوی مدیریت", "home")] if path != "home" else [])
        kb = buttons([(t, "a:" + p) for t, p in rows])
        if page.photo:
            await m.answer_photo(page.photo)
        await m.answer(page.text[:4050], reply_markup=kb)


@router.message(F.text == ADMIN)
@router.message(Command("admin", "addproduct", "addcategory"))
async def panel(m: Message, state: FSMContext):
    path = {"/addproduct": "edit:prod:0", "/addcategory": "edit:cat:0"}.get(
        m.text, "home"
    )
    await render(m, state, path)


@router.callback_query(F.data.startswith("a:"))
async def admin_click(c: CallbackQuery, state: FSMContext):
    await c.answer()
    path = c.data[2:]
    if path.startswith("run:"):
        await state.clear()
        result = await save(path, {}, c.from_user.id, c.bot, c.id)
        await c.message.answer(
            result, reply_markup=buttons([("منوی مدیریت", "a:home")])
        )
    else:
        await render(c.message, state, path)


@router.message(Form.editing)
async def edit(m: Message, state: FSMContext):
    data = await state.get_data()
    k = data["keys"][data["step"]]
    if k == "photo_file_id" and m.photo:
        data["values"][k] = m.photo[-1].file_id
    elif m.text and m.text != "/skip":
        data["values"][k] = m.text
    elif m.text != "/skip":
        await m.answer("لطفاً مقدار خواسته‌شده را وارد کنید.")
        return
    data["step"] += 1
    if data["step"] < len(data["keys"]):
        await state.set_data(data)
        await ask(m, data)
        return
    await state.clear()
    try:
        result = await save(
            data["submit"], data["values"], m.from_user.id, m.bot, data["key"]
        )
    except ShopError as exc:
        result = str(exc) + "\nفرم را دوباره از منوی مدیریت باز کنید."
    await m.answer(result, reply_markup=buttons([("منوی مدیریت", "a:home")]))
