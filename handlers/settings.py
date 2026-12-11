import logging
from contextlib import suppress
from html import escape

from aiogram import F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command
from aiogram.types import CallbackQuery, Message

import db
import screens
from commands import set_chat_commands
from handlers.common import (
    CONTROLLED_COMMANDS,
    Target,
    action,
    action_prefix,
    admin_only,
    campus_prompt,
    in_group,
    profile,
    reply_keyboard,
    split_target,
    target,
)
from i18n import LANGS, all_langs, day_short, lang_name, t
from keyboards.menu import access_keyboard, campus_keyboard, language_keyboard, settings_keyboard
from menu.models import CAMPUSES

log = logging.getLogger(__name__)
router = Router()


def days_label(days: str, lang: str) -> str:
    return ", ".join(day_short(lang, int(d)) for d in sorted(days))


async def settings_view(tgt: Target) -> dict:
    lang = tgt.lang
    subscribed, hhmm, days = await db.get_notify(tgt.cid)
    show_prices = await db.get_show_prices(tgt.cid)
    ghost = await db.get_ghost_mode(tgt.cid)
    full_daily = await db.get_full_daily(tgt.cid)
    daily = f"{t(lang, 'daily_on')} · {hhmm} · {days_label(days, lang)}" if subscribed else t(lang, "daily_off")
    if subscribed and not full_daily:
        daily += f" · ✂️ {t(lang, 'daily_short')}"
    if subscribed and ghost:
        daily += f" · 👻 {t(lang, 'ghost_short')}"
    prices = t(lang, "daily_on" if show_prices else "daily_off")
    header = t(lang, "settings_header_group", title=escape(tgt.name)) if tgt.remote else t(lang, "settings_header")
    text = t(
        lang, "settings",
        header=header,
        campus=tgt.campus or t(lang, "no_campus"),
        language=lang_name(tgt.chat_lang),
        daily=daily,
        prices=prices,
    )
    # A DM's own settings lead to the user's groups, and a group opened from there leads back.
    my_groups = tgt.remote or not tgt.group
    markup = settings_keyboard(
        lang, subscribed, show_prices, group=tgt.group, ghost=ghost, suffix=tgt.suffix, my_groups=my_groups,
        full_daily=full_daily,
    )
    return {"text": text, "reply_markup": markup}


def pick_campus_text(event: Message | CallbackQuery, tgt: Target) -> str:
    if tgt.remote:
        return t(tgt.lang, "pick_campus_remote", title=escape(tgt.name))
    return campus_prompt(event, tgt.lang)


@router.message(Command("settings"))
@router.message(F.text.in_(all_langs("btn_settings")))
async def show_settings(message: Message):
    if not (tgt := await target(message)):
        return
    await screens.send(message, "settings", **await settings_view(tgt))


@router.callback_query(action("settings:open"))
async def open_settings(callback: CallbackQuery):
    """A group picked from 👥 My groups, or ⬅️ back to the user's own settings."""
    if not (tgt := await target(callback, split_target(callback.data)[1])):
        return
    await screens.edit(callback.message, **await settings_view(tgt))
    await callback.answer()


@router.message(Command("campus"))
async def ask_campus(message: Message):
    campus, lang = await profile(message)
    if not await admin_only(message, lang):
        return
    await screens.send(message, "location", campus_prompt(message, lang), reply_markup=campus_keyboard(campus))


@router.callback_query(action("settings:campus"))
async def ask_campus_from_settings(callback: CallbackQuery):
    if not (tgt := await target(callback, split_target(callback.data)[1])):
        return
    markup = campus_keyboard(tgt.campus, tgt.suffix)
    await screens.edit(callback.message, pick_campus_text(callback, tgt), reply_markup=markup, picture="location")
    await callback.answer()


@router.callback_query(action_prefix("campus:"))
async def save_campus(callback: CallbackQuery):
    data, gid = split_target(callback.data)
    campus = data.removeprefix("campus:")
    if campus not in CAMPUSES:
        await callback.answer()
        return

    if not (tgt := await target(callback, gid)):
        return
    previous, lang = tgt.campus, tgt.lang
    await db.set_campus(tgt.cid, campus)
    log.info("Chat %s picked campus %s%s", tgt.cid, campus, " from a DM" if tgt.remote else "")
    tgt.campus = campus
    if previous or tgt.remote:
        await screens.edit(callback.message, **await settings_view(tgt), picture="settings")
    else:
        # A first-time user has no bottom keyboard yet, and only a new message can add one.
        with suppress(TelegramBadRequest):
            await callback.message.delete()
        if in_group(callback):
            await callback.message.answer(t(lang, "campus_saved_group", campus=campus))
        else:
            await callback.message.answer(t(lang, "campus_saved", campus=campus), reply_markup=reply_keyboard(callback, lang))
    await callback.answer()


@router.message(Command("language"))
async def ask_lang(message: Message):
    _, lang = await profile(message)
    if not await admin_only(message, lang):
        return
    await message.answer(t(lang, "pick_lang"), reply_markup=language_keyboard(lang))


@router.callback_query(action("settings:lang"))
async def ask_lang_from_settings(callback: CallbackQuery):
    if not (tgt := await target(callback, split_target(callback.data)[1])):
        return
    text = t(tgt.lang, "pick_lang_group", title=escape(tgt.name)) if tgt.remote else t(tgt.lang, "pick_lang")
    await screens.edit(callback.message, text, reply_markup=language_keyboard(tgt.chat_lang, tgt.suffix))
    await callback.answer()


@router.callback_query(action_prefix("lang:"))
async def save_lang(callback: CallbackQuery):
    data, gid = split_target(callback.data)
    lang = data.removeprefix("lang:")
    if lang not in LANGS:
        await callback.answer()
        return
    if not (tgt := await target(callback, gid)):
        return
    await db.set_lang(tgt.cid, lang)
    log.info("Chat %s switched to %s%s", tgt.cid, lang, " from a DM" if tgt.remote else "")
    tgt.chat_lang = lang
    if not tgt.remote:
        tgt.lang = lang  # a group managed from a DM changes, the DM's own screens don't
    await screens.edit(callback.message, **await settings_view(tgt))
    # A new message is the only way to swap the bottom keyboard to the new language. Groups have none.
    if not tgt.remote and not in_group(callback):
        await callback.message.answer(t(lang, "lang_saved"), reply_markup=reply_keyboard(callback, lang))
    await callback.answer()


@router.callback_query(action("settings:prices"))
async def toggle_prices(callback: CallbackQuery):
    if not (tgt := await target(callback, split_target(callback.data)[1])):
        return
    show = not await db.get_show_prices(tgt.cid)
    await db.set_show_prices(tgt.cid, show)
    log.info("Chat %s turned menu prices %s", tgt.cid, "on" if show else "off")
    await screens.edit(callback.message, **await settings_view(tgt))
    await callback.answer()


def access_view(restricted: set[str], tgt: Target) -> dict:
    return {
        "text": t(tgt.lang, "command_access"),
        "reply_markup": access_keyboard(CONTROLLED_COMMANDS, restricted, tgt.lang, tgt.suffix),
    }


@router.callback_query(action("settings:access"))
async def show_access(callback: CallbackQuery):
    if not (tgt := await target(callback, split_target(callback.data)[1])):
        return
    if not tgt.group:  # only groups have members to restrict
        await callback.answer()
        return
    await screens.edit(callback.message, **access_view(await db.get_admin_commands(tgt.cid), tgt))
    await callback.answer()


@router.callback_query(action_prefix("access:"))
async def toggle_access(callback: CallbackQuery):
    data, gid = split_target(callback.data)
    choice = data.removeprefix("access:")
    if choice != "done" and choice not in CONTROLLED_COMMANDS:
        await callback.answer()
        return
    if not (tgt := await target(callback, gid)):
        return
    if not tgt.group:
        await callback.answer()
        return
    if choice == "done":
        await screens.edit(callback.message, **await settings_view(tgt))
        await callback.answer()
        return

    restricted = await db.get_admin_commands(tgt.cid) ^ {choice}
    await db.set_admin_commands(tgt.cid, restricted)
    await set_chat_commands(callback.bot, tgt.cid, restricted)
    log.info("Chat %s: /%s is now for %s", tgt.cid, choice, "admins" if choice in restricted else "everyone")
    await screens.edit(callback.message, **access_view(restricted, tgt))
    await callback.answer()
