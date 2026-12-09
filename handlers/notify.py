import logging
import re
from html import escape

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, ForceReply, Message

import db
import screens
from handlers.common import admin_only, campus_prompt, chat_id, in_group, profile
from handlers.settings import settings_view
from i18n import t
from keyboards.menu import campus_keyboard, notify_days_keyboard

TIME_PATTERN = re.compile(r"(\d{1,2})[:.h](\d{2})")
WEEKDAYS = {"0", "1", "2", "3", "4"}

log = logging.getLogger(__name__)
router = Router()


class NotifyForm(StatesGroup):
    time = State()


def parse_time(text: str) -> str | None:
    match = TIME_PATTERN.fullmatch(text.strip().lower())
    if not match:
        return None
    hour, minute = int(match[1]), int(match[2])
    if hour > 23 or minute > 59:
        return None
    return f"{hour:02}:{minute:02}"


async def toggle_subscription(cid: int) -> tuple[bool, str]:
    subscribed, hhmm, _ = await db.get_notify(cid)
    subscribed = not subscribed
    await db.set_subscribed(cid, subscribed)
    log.info("Chat %s %s the daily menu", cid, "subscribed to" if subscribed else "unsubscribed from")
    return subscribed, hhmm


@router.message(Command("subscribe"))
async def subscribe(message: Message):
    campus, lang = await profile(message)
    if not await admin_only(message, lang):
        return
    if not campus:
        await screens.send(message, "location", campus_prompt(message, lang), reply_markup=campus_keyboard())
        return
    subscribed, hhmm = await toggle_subscription(chat_id(message))
    on = "subscribed_group" if in_group(message) else "subscribed"
    await message.answer(t(lang, on, time=hhmm) if subscribed else t(lang, "unsubscribed"))


@router.callback_query(F.data == "settings:subscribe")
async def subscribe_from_settings(callback: CallbackQuery):
    campus, lang = await profile(callback)
    if not await admin_only(callback, lang):
        return
    if not campus:
        await screens.edit(callback.message, campus_prompt(callback, lang), reply_markup=campus_keyboard(), picture="location")
        await callback.answer()
        return
    await toggle_subscription(chat_id(callback))
    await screens.edit(callback.message, **await settings_view(chat_id(callback), campus, lang))
    await callback.answer()


@router.callback_query(F.data == "settings:ghost")
async def toggle_ghost(callback: CallbackQuery):
    campus, lang = await profile(callback)
    if not await admin_only(callback, lang):
        return
    cid = chat_id(callback)
    if not (await db.get_notify(cid))[0]:
        # A stale button from before the daily menu was turned off.
        await screens.edit(callback.message, **await settings_view(cid, campus, lang))
        await callback.answer()
        return
    ghost = not await db.get_ghost_mode(cid)
    # Turning it off forgets the last menu, which then stays in the chat.
    await db.set_ghost_mode(cid, ghost)
    log.info("Chat %s turned ghost mode %s", cid, "on" if ghost else "off")
    await screens.edit(callback.message, **await settings_view(cid, campus, lang))
    await callback.answer(t(lang, "ghost_on_hint") if ghost else None)


@router.callback_query(F.data == "settings:time")
async def ask_time(callback: CallbackQuery, state: FSMContext):
    _, lang = await profile(callback)
    if not await admin_only(callback, lang):
        return
    await state.set_state(NotifyForm.time)
    if in_group(callback):
        # Bots in groups only see replies to their own messages, so ask the admin to reply.
        user = callback.from_user
        name = f'<a href="tg://user?id={user.id}">{escape(user.first_name)}</a>'
        await callback.message.answer(t(lang, "ask_time_group", name=name), reply_markup=ForceReply(selective=True))
    else:
        await callback.message.answer(t(lang, "ask_time"))
    await callback.answer()


@router.message(NotifyForm.time, Command("cancel"))
async def cancel_time(message: Message, state: FSMContext):
    _, lang = await profile(message)
    await state.clear()
    await message.answer(t(lang, "time_cancelled"))


@router.message(NotifyForm.time, F.text)
async def save_time(message: Message, state: FSMContext):
    _, lang = await profile(message)
    hhmm = parse_time(message.text)
    # One try only, so a forgotten prompt doesn't swallow the user's messages later on.
    await state.clear()
    # The prompt is per person, but they may have lost admin rights since asking for it.
    if not await admin_only(message, lang):
        return
    if not hhmm:
        await message.answer(t(lang, "bad_time"))
        return
    await db.set_notify_time(chat_id(message), hhmm)
    log.info("Chat %s set the daily menu to %s", chat_id(message), hhmm)
    await message.answer(t(lang, "time_saved", time=hhmm))


@router.callback_query(F.data == "settings:days")
async def ask_days(callback: CallbackQuery):
    _, lang = await profile(callback)
    if not await admin_only(callback, lang):
        return
    _, _, days = await db.get_notify(chat_id(callback))
    await screens.edit(callback.message, t(lang, "pick_days"), reply_markup=notify_days_keyboard(days, lang))
    await callback.answer()


@router.callback_query(F.data.startswith("ndays:"))
async def toggle_day(callback: CallbackQuery):
    campus, lang = await profile(callback)
    if not await admin_only(callback, lang):
        return
    choice = callback.data.removeprefix("ndays:")
    if choice == "done":
        await screens.edit(callback.message, **await settings_view(chat_id(callback), campus, lang))
        await callback.answer()
        return
    if choice not in WEEKDAYS:
        await callback.answer()
        return

    _, _, days = await db.get_notify(chat_id(callback))
    days = days.replace(choice, "") if choice in days else "".join(sorted(days + choice))
    if not days:
        await callback.answer(t(lang, "need_a_day"), show_alert=True)
        return
    await db.set_notify_days(chat_id(callback), days)
    await screens.edit(callback.message, t(lang, "pick_days"), reply_markup=notify_days_keyboard(days, lang))
    await callback.answer()
