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
from handlers.common import action, action_prefix, admin_only, campus_prompt, chat_id, in_group, profile, split_target, target
from handlers.settings import pick_campus_text, settings_view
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


@router.callback_query(action("settings:subscribe"))
async def subscribe_from_settings(callback: CallbackQuery):
    if not (tgt := await target(callback, split_target(callback.data)[1])):
        return
    if not tgt.campus:
        markup = campus_keyboard(suffix=tgt.suffix)
        await screens.edit(callback.message, pick_campus_text(callback, tgt), reply_markup=markup, picture="location")
        await callback.answer()
        return
    await toggle_subscription(tgt.cid)
    await screens.edit(callback.message, **await settings_view(tgt))
    await callback.answer()


@router.callback_query(action("settings:ghost"))
async def toggle_ghost(callback: CallbackQuery):
    if not (tgt := await target(callback, split_target(callback.data)[1])):
        return
    if not (await db.get_notify(tgt.cid))[0]:
        # A stale button from before the daily menu was turned off.
        await screens.edit(callback.message, **await settings_view(tgt))
        await callback.answer()
        return
    ghost = not await db.get_ghost_mode(tgt.cid)
    # Turning it off forgets the last menu, which then stays in the chat.
    await db.set_ghost_mode(tgt.cid, ghost)
    log.info("Chat %s turned ghost mode %s", tgt.cid, "on" if ghost else "off")
    await screens.edit(callback.message, **await settings_view(tgt))
    await callback.answer(t(tgt.lang, "ghost_on_hint") if ghost else None)


@router.callback_query(action("settings:style"))
async def toggle_daily_style(callback: CallbackQuery):
    """Daily menu: the full day with its picture, or just the hot meal as text."""
    if not (tgt := await target(callback, split_target(callback.data)[1])):
        return
    if not (await db.get_notify(tgt.cid))[0]:
        # A stale button from before the daily menu was turned off.
        await screens.edit(callback.message, **await settings_view(tgt))
        await callback.answer()
        return
    full = not await db.get_full_daily(tgt.cid)
    await db.set_full_daily(tgt.cid, full)
    log.info("Chat %s switched the daily menu to %s", tgt.cid, "full" if full else "short")
    await screens.edit(callback.message, **await settings_view(tgt))
    await callback.answer()


@router.callback_query(action("settings:time"))
async def ask_time(callback: CallbackQuery, state: FSMContext):
    if not (tgt := await target(callback, split_target(callback.data)[1])):
        return
    lang = tgt.lang
    await state.set_state(NotifyForm.time)
    # The one thing a button can't carry to the reply: which group the time is for.
    await state.set_data({"target": tgt.cid} if tgt.remote else {})
    if tgt.remote:
        await callback.message.answer(t(lang, "ask_time_remote", title=escape(tgt.name)))
    elif in_group(callback):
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
    gid = (await state.get_data()).get("target")
    hhmm = parse_time(message.text)
    # One try only, so a forgotten prompt doesn't swallow the user's messages later on.
    await state.clear()
    # The prompt is per person, but they may have lost admin rights since asking for it.
    if not (tgt := await target(message, gid)):
        return
    if not hhmm:
        await message.answer(t(tgt.lang, "bad_time"))
        return
    await db.set_notify_time(tgt.cid, hhmm)
    log.info("Chat %s set the daily menu to %s", tgt.cid, hhmm)
    if tgt.remote:
        await message.answer(t(tgt.lang, "time_saved_remote", time=hhmm, title=escape(tgt.name)))
    else:
        await message.answer(t(tgt.lang, "time_saved", time=hhmm))


@router.callback_query(action("settings:days"))
async def ask_days(callback: CallbackQuery):
    if not (tgt := await target(callback, split_target(callback.data)[1])):
        return
    _, _, days = await db.get_notify(tgt.cid)
    await screens.edit(callback.message, t(tgt.lang, "pick_days"), reply_markup=notify_days_keyboard(days, tgt.lang, tgt.suffix))
    await callback.answer()


@router.callback_query(action_prefix("ndays:"))
async def toggle_day(callback: CallbackQuery):
    data, gid = split_target(callback.data)
    if not (tgt := await target(callback, gid)):
        return
    lang = tgt.lang
    choice = data.removeprefix("ndays:")
    if choice == "done":
        await screens.edit(callback.message, **await settings_view(tgt))
        await callback.answer()
        return
    if choice not in WEEKDAYS:
        await callback.answer()
        return

    _, _, days = await db.get_notify(tgt.cid)
    days = days.replace(choice, "") if choice in days else "".join(sorted(days + choice))
    if not days:
        await callback.answer(t(lang, "need_a_day"), show_alert=True)
        return
    await db.set_notify_days(tgt.cid, days)
    await screens.edit(callback.message, t(lang, "pick_days"), reply_markup=notify_days_keyboard(days, lang, tgt.suffix))
    await callback.answer()
