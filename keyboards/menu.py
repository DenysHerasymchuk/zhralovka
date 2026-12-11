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


def campus_keyboard(current: str | None = None, suffix: str = "") -> InlineKeyboardMarkup:
    """The campuses, current one marked; asuffix (":<group id>") makes each tap act on a group managed from a DM."""
    buttons = [
        InlineKeyboardButton(
            text=f"📍 {campus}" if campus == current else campus,
            callback_data=f"campus:{campus}{suffix}",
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
    lang: str,
    subscribed: bool,
    show_prices: bool,
    group: bool = False,
    ghost: bool = False,
    suffix: str = "",
    my_groups: bool = False,
    full_daily: bool = False,
) -> InlineKeyboardMarkup:
    """The settings buttons; suffix (":<group id>") makes each tap act on a group managed from a DM.

    my_groups adds the way to the user's groups: 👥 in their own settings, ⬅️ in a group's opened from there.
    """
    daily = t(lang, "btn_daily_off" if subscribed else "btn_daily_on")
    prices = t(lang, "btn_hide_prices" if show_prices else "btn_show_prices")
    rows = [
        [InlineKeyboardButton(text=t(lang, "btn_change_campus"), callback_data=f"settings:campus{suffix}")],
        [InlineKeyboardButton(text=t(lang, "btn_change_lang"), callback_data=f"settings:lang{suffix}")],
        [InlineKeyboardButton(text=prices, callback_data=f"settings:prices{suffix}")],
        [InlineKeyboardButton(text=daily, callback_data=f"settings:subscribe{suffix}")],
    ]
    if subscribed:
        rows.append([
            InlineKeyboardButton(text=t(lang, "btn_change_time"), callback_data=f"settings:time{suffix}"),
            InlineKeyboardButton(text=t(lang, "btn_change_days"), callback_data=f"settings:days{suffix}"),
        ])
        ghost_label = t(lang, "btn_ghost_off" if ghost else "btn_ghost_on")
        rows.append([InlineKeyboardButton(text=ghost_label, callback_data=f"settings:ghost{suffix}")])
        style_label = t(lang, "btn_daily_short" if full_daily else "btn_daily_full")
        rows.append([InlineKeyboardButton(text=style_label, callback_data=f"settings:style{suffix}")])
    if group:
        rows.append([InlineKeyboardButton(text=t(lang, "btn_command_access"), callback_data=f"settings:access{suffix}")])
    if my_groups:
        label = "btn_back_my_groups" if suffix else "btn_my_groups"
        rows.append([InlineKeyboardButton(text=t(lang, label), callback_data="groups:list")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def groups_keyboard(groups: list[tuple[int, str | None]], lang: str) -> InlineKeyboardMarkup:
    """One button per group the user manages, then back to their own settings."""
    rows = [
        [InlineKeyboardButton(text=f"👥 {title or gid}", callback_data=f"settings:open:{gid}")]
        for gid, title in groups
    ]
    rows.append([InlineKeyboardButton(text=t(lang, "btn_back_settings"), callback_data="settings:open")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def access_keyboard(commands, restricted: set[str], lang: str, suffix: str = "") -> InlineKeyboardMarkup:
    """One row per command, tap to switch between everyone and admins only; suffix (":<group id>") makes each tap act on a group managed from a DM."""
    rows = [
        [InlineKeyboardButton(
            text=f"/{cmd} · {t(lang, 'access_admins' if cmd in restricted else 'access_everyone')}",
            callback_data=f"access:{cmd}{suffix}",
        )]
        for cmd in commands
    ]
    rows.append([InlineKeyboardButton(text=t(lang, "btn_done"), callback_data=f"access:done{suffix}")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def prices_keyboard(selected: int) -> InlineKeyboardMarkup:
    buttons = [
        InlineKeyboardButton(text=f"✅ {s.emoji}" if i == selected else s.emoji, callback_data=f"prices:{i}")
        for i, s in enumerate(SECTIONS)
    ]
    return InlineKeyboardMarkup(inline_keyboard=[buttons])


def notify_days_keyboard(days: str, lang: str, suffix: str = "") -> InlineKeyboardMarkup:
    """Weekdays to tick for the daily menu; suffix (":<group id>") makes each tap act on a group managed from a DM."""
    buttons = [
        InlineKeyboardButton(
            text=f"✅ {day_short(lang, day)}" if str(day) in days else day_short(lang, day),
            callback_data=f"ndays:{day}{suffix}",
        )
        for day in range(5)
    ]
    done = InlineKeyboardButton(text=t(lang, "btn_done"), callback_data=f"ndays:done{suffix}")
    return InlineKeyboardMarkup(inline_keyboard=[buttons, [done]])


def language_keyboard(current: str, suffix: str = "") -> InlineKeyboardMarkup:
    """The languages, current one ticked; suffix (":<group id>") makes each tap act on a group managed from a DM."""
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=f"✅ {name}" if code == current else name, callback_data=f"lang:{code}{suffix}")]
        for code, name in LANG_NAMES.items()
    ])
