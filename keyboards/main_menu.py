from aiogram.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    ReplyKeyboardMarkup,
)

CATALOG = "🎬 لیست فیلم‌ها | خرید"
ACCOUNT = "👤 حساب کاربری"
SUPPORT = "☎️ پشتیبانی"
ADMIN = "⚙️ مدیریت فروشگاه"


def main_menu(admin=False):
    rows = [[CATALOG], [ACCOUNT, SUPPORT]]
    if admin:
        rows.append([ADMIN])
    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text=t) for t in row] for row in rows],
        resize_keyboard=True,
    )


def buttons(items):
    return (
        InlineKeyboardMarkup(
            inline_keyboard=[
                [InlineKeyboardButton(text=label, callback_data=path)]
                for label, path in items
            ]
        )
        if items
        else None
    )
