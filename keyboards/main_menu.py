from aiogram.types import ReplyKeyboardMarkup, KeyboardButton

def main_menu():
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="🎬 لیست فیلم‌ها | خرید")],
            [KeyboardButton(text="💰 خرید سکه"), KeyboardButton(text="👤 حساب کاربری")],
            [KeyboardButton(text="🌑 سکه رایگان"), KeyboardButton(text="✅ کانال اعتماد")],
            [KeyboardButton(text="📚 نمونه فیلم‌ها"), KeyboardButton(text="🔎 جستجوی پک")],
            [KeyboardButton(text="☎️ پشتیبانی")],
        ],
        resize_keyboard=True,
        input_field_placeholder="یکی از گزینه‌ها را انتخاب کنید...",
    )
