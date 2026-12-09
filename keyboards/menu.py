from datetime import date, timedelta

from aiogram.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    ReplyKeyboardMarkup,
)

from i18n import LANG_NAMES, day_short, t
from menu.models import CAMPUSES
from menu.prices import SECTIONS


def main_keyboard(lang: str) -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text=t(lang, "btn_today")), KeyboardButton(text=t(lang, "btn_week"))],
            [KeyboardButton(text=t(lang, "btn_settings"))],
        ],
        resize_keyboard=True,
        is_persistent=True,
        input_field_placeholder=t(lang, "placeholder"),
    )


def campus_keyboard(current: str | None = None) -> InlineKeyboardMarkup:
    buttons = [
        InlineKeyboardButton(
            text=f"📍 {campus}" if campus == current else campus,
            callback_data=f"campus:{campus}",
        )
        for campus in CAMPUSES
    ]
    return InlineKeyboardMarkup(inline_keyboard=[buttons[i:i + 2] for i in range(0, len(buttons), 2)])


def days_keyboard(start: date, selected: int, lang: str) -> InlineKeyboardMarkup:
    buttons = []
    for day in range(5):
        label = f"{day_short(lang, day)} {(start + timedelta(days=day)).day}"
        buttons.append(
            InlineKeyboardButton(
                text="🇺🇦" if day == selected else label,
                callback_data=f"day:{day}",
            )
        )
    return InlineKeyboardMarkup(inline_keyboard=[buttons])


def day_nav_keyboard(day: int, lang: str, prefix: str = "nav") -> InlineKeyboardMarkup | None:
    """⬅️/➡️ between weekdays; prefix picks the handler ("nav" full menu, "hot" hot meal only)."""
    buttons = []
    if day > 0:
        buttons.append(InlineKeyboardButton(text=t(lang, "btn_prev_day"), callback_data=f"{prefix}:{day - 1}"))
    if day < 4:
        buttons.append(InlineKeyboardButton(text=t(lang, "btn_next_day"), callback_data=f"{prefix}:{day + 1}"))
    return InlineKeyboardMarkup(inline_keyboard=[buttons]) if buttons else None


def settings_keyboard(
    lang: str, subscribed: bool, show_prices: bool, group: bool = False, ghost: bool = False
) -> InlineKeyboardMarkup:
    daily = t(lang, "btn_daily_off" if subscribed else "btn_daily_on")
    prices = t(lang, "btn_hide_prices" if show_prices else "btn_show_prices")
    rows = [
        [InlineKeyboardButton(text=t(lang, "btn_change_campus"), callback_data="settings:campus")],
        [InlineKeyboardButton(text=t(lang, "btn_change_lang"), callback_data="settings:lang")],
        [InlineKeyboardButton(text=prices, callback_data="settings:prices")],
        [InlineKeyboardButton(text=daily, callback_data="settings:subscribe")],
    ]
    if subscribed:
        rows.append([
            InlineKeyboardButton(text=t(lang, "btn_change_time"), callback_data="settings:time"),
            InlineKeyboardButton(text=t(lang, "btn_change_days"), callback_data="settings:days"),
        ])
        ghost_label = t(lang, "btn_ghost_off" if ghost else "btn_ghost_on")
        rows.append([InlineKeyboardButton(text=ghost_label, callback_data="settings:ghost")])
    if group:
        rows.append([InlineKeyboardButton(text=t(lang, "btn_command_access"), callback_data="settings:access")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def access_keyboard(commands, restricted: set[str], lang: str) -> InlineKeyboardMarkup:
    """One row per command, tap to switch between everyone and admins only."""
    rows = [
        [InlineKeyboardButton(
            text=f"/{cmd} · {t(lang, 'access_admins' if cmd in restricted else 'access_everyone')}",
            callback_data=f"access:{cmd}",
        )]
        for cmd in commands
    ]
    rows.append([InlineKeyboardButton(text=t(lang, "btn_done"), callback_data="access:done")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def prices_keyboard(selected: int) -> InlineKeyboardMarkup:
    buttons = [
        InlineKeyboardButton(text=f"✅ {s.emoji}" if i == selected else s.emoji, callback_data=f"prices:{i}")
        for i, s in enumerate(SECTIONS)
    ]
    return InlineKeyboardMarkup(inline_keyboard=[buttons])


def notify_days_keyboard(days: str, lang: str) -> InlineKeyboardMarkup:
    buttons = [
        InlineKeyboardButton(
            text=f"✅ {day_short(lang, day)}" if str(day) in days else day_short(lang, day),
            callback_data=f"ndays:{day}",
        )
        for day in range(5)
    ]
    done = InlineKeyboardButton(text=t(lang, "btn_done"), callback_data="ndays:done")
    return InlineKeyboardMarkup(inline_keyboard=[buttons, [done]])


def language_keyboard(current: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=f"✅ {name}" if code == current else name, callback_data=f"lang:{code}")]
        for code, name in LANG_NAMES.items()
    ])
