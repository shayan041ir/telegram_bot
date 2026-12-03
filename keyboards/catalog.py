
from aiogram.types import (
    InlineKeyboardMarkup,
    InlineKeyboardButton,
)


def categories_keyboard(categories):

    buttons = []

    for category in categories:
        buttons.append([
            InlineKeyboardButton(
                text=f"🎬 {category.title}",
                callback_data=f"cat:{category.id}"
            )
        ])

    return InlineKeyboardMarkup(
        inline_keyboard=buttons
    )


def products_keyboard(products):

    buttons = []

    for product in products:
        buttons.append([
            InlineKeyboardButton(
                text=f"🎞 {product.title}",
                callback_data=f"prod:{product.id}"
            )
        ])

    buttons.append([
        InlineKeyboardButton(
            text="⬅️ بازگشت",
            callback_data="catalog"
        )
    ])

    return InlineKeyboardMarkup(
        inline_keyboard=buttons
    )
