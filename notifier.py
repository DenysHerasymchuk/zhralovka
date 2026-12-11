import asyncio
import logging
import time
from datetime import date, datetime

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError, TelegramForbiddenError, TelegramMigrateToChat, TelegramRetryAfter
from aiogram.types import Message

import db
import screens
from config import TIMEZONE
from formatting import format_day, format_hot_meal, has_hot_meal
from keyboards.menu import day_nav_keyboard
from menu.client import NEW_WEEK_AT, MenuUnavailable, fetch_week
from menu.models import DAYS, Week, covers
from menu.translate import localize, prewarm

# Telegram limit: ~30 messages per second.
SEND_INTERVAL = 0.05

log = logging.getLogger(__name__)


async def send_due(bot: Bot, today: date, hhmm: str) -> int:
    day = today.weekday()
    # The tick's time, so a 23:59 run that spills past midnight still counts as that day.
    sent_at = int(datetime.fromisoformat(f"{today.isoformat()}T{hhmm}").replace(tzinfo=TIMEZONE).timestamp())
    by_campus: dict[str, list[tuple[int, str, bool, bool, bool]]] = {}
    for chat, campus, lang, prices, ghost, full in await db.subscribers_due(day, hhmm):
        by_campus.setdefault(campus, []).append((chat, lang, bool(prices), bool(ghost), bool(full)))
    if not by_campus:
        return 0

    sent = 0
    for campus, chats in by_campus.items():
        try:
            week = await fetch_week(campus)
        except MenuUnavailable:
            log.warning("Daily menu skipped for %s: menu service unavailable", campus)
            continue
        if not week or not covers(week, today) or not week.days[DAYS[day]]:
            log.info("Daily menu skipped for %s: no menu for today yet", campus)
            continue
        # A short menu would only say there's no hot meal, so on such a day everyone gets the full one.
        hot = has_hot_meal(week, day)
        if not hot:
            log.info("No hot meal for %s today: short daily menus are sent in full", campus)

        localized: dict[str, Week] = {}
        for chat, lang, prices, ghost, full in chats:
            if lang not in localized:
                localized[lang] = await localize(week, lang)
            daily = (localized[lang], day, lang, campus, prices, full or not hot)
            try:
                try:
                    message = await send_menu(bot, chat, *daily)
                except TelegramMigrateToChat as moved:
                    # The group became a supergroup since it subscribed; follow it to the new id.
                    await db.move_chat(chat, moved.migrate_to_chat_id)
                    chat = moved.migrate_to_chat_id
                    message = await send_menu(bot, chat, *daily)
                sent += 1
                if ghost:
                    try:
                        await remember_for_midnight(bot, chat, message.message_id, sent_at)
                    except Exception:
                        # Worst case one menu is never deleted; the other chats still get theirs.
                        log.exception("Ghost mode: couldn't remember the menu in %s", chat)
            except TelegramForbiddenError:
                await db.set_subscribed(chat, False)
                log.info("Chat %s blocked or removed the bot, unsubscribed", chat)
            except TelegramAPIError as exc:
                log.warning("Daily menu to %s failed: %r", chat, exc)
            await asyncio.sleep(SEND_INTERVAL)

    log.info("Daily menu for %s sent to %d chats", hhmm, sent)
    return sent


async def send_menu(
    bot: Bot, chat: int, week: Week, day: int, lang: str, campus: str, prices: bool, full: bool
) -> Message:
    """The full day with its picture and day buttons, or just the hot meal as text with no buttons, like /shortm."""
    if full:
        text = format_day(week, day, lang, campus, prices)
        return await screens.send_to(bot, chat, "daily", text, reply_markup=day_nav_keyboard(day, lang))
    return await screens.send_text_to(bot, chat, format_hot_meal(week, day, lang, campus, prices))


async def remember_for_midnight(bot: Bot, chat: int, message_id: int, sent_at: int) -> None:
    """Ghost mode: keep the daily menu's id so it can be deleted at midnight."""
    # A second menu on the same day (the time was moved past it) replaces the first, so none is left behind.
    if previous := await db.get_last_daily(chat):
        await delete_daily(bot, chat, previous[0])
    await db.set_last_daily(chat, message_id, sent_at)


async def delete_daily(bot: Bot, chat: int, message_id: int) -> None:
    try:
        await bot.delete_message(chat, message_id)
    except TelegramRetryAfter as exc:
        log.info("Ghost mode: rate limited deleting in %s, retrying next minute: %r", chat, exc)
        return  # keep the id so the next tick tries again
    except TelegramAPIError as exc:
        # Already deleted by someone, bot removed, or past Telegram's 48-hour limit; nothing to retry.
        log.info("Ghost mode: couldn't delete message %s in %s: %r", message_id, chat, exc)
    await db.clear_last_daily(chat)


async def delete_stale(bot: Bot, now: datetime) -> int:
    """Ghost mode: delete daily menus sent before today. Catches up after downtime over midnight."""
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    stale = await db.stale_ghost_messages(int(midnight.timestamp()))
    for chat, message_id in stale:
        await delete_daily(bot, chat, message_id)
        await asyncio.sleep(SEND_INTERVAL)
    if stale:
        log.info("Ghost mode: cleared %d daily menus", len(stale))
    return len(stale)


async def run(bot: Bot) -> None:
    while True:
        # +0.5s so an early wake-up can't read the previous minute.
        await asyncio.sleep(60 - time.time() % 60 + 0.5)
        now = datetime.now(TIMEZONE)
        # The new week is due Monday at NEW_WEEK_AT; translate it then. Later changes are translated on first view.
        if now.weekday() == 0 and now.strftime("%H:%M") == NEW_WEEK_AT.strftime("%H:%M"):
            try:
                await prewarm()
            except Exception:
                log.exception("Translation prewarm failed")
        # Every day, weekends included, so Friday's menu is gone by Saturday.
        try:
            await delete_stale(bot, now)
        except Exception:
            log.exception("Ghost mode cleanup failed")
        if now.weekday() >= 5:
            continue
        try:
            await send_due(bot, now.date(), now.strftime("%H:%M"))
        except Exception:
            log.exception("Daily menu run failed")
