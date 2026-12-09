"""👥 My chats: the groups a user manages, so they can change those groups' settings from their DM."""
import logging

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramAPIError, TelegramBadRequest, TelegramForbiddenError, TelegramMigrateToChat
from aiogram.filters import Command
from aiogram.types import CallbackQuery, Message

import db
import screens
from handlers.common import ADMIN_STATUSES, in_private, member_status, profile
from i18n import t
from keyboards.menu import chats_keyboard

log = logging.getLogger(__name__)
router = Router()

# Each listed group costs a call to Telegram, so the list stops here.
MAX_CHATS = 20


async def _status(bot: Bot, gid: int, user: int) -> tuple[int, str | None]:
    """(chat id, status), following a group that became a supergroup. Status None: forget this group."""
    try:
        return gid, await member_status(bot, gid, user)
    except TelegramMigrateToChat as moved:
        await db.move_chat(gid, moved.migrate_to_chat_id)
        return await _status(bot, moved.migrate_to_chat_id, user)
    except (TelegramForbiddenError, TelegramBadRequest) as exc:
        log.info("Group %s is out of reach for user %s: %r", gid, user, exc)
        return gid, None


async def my_chats(bot: Bot, user: int) -> list[tuple[int, str | None]]:
    """Groups the bot saw this user manage, checked now: ones they no longer manage or the bot left are dropped."""
    chats = []
    for gid, title in await db.managed_chats(user, MAX_CHATS):
        try:
            gid, status = await _status(bot, gid, user)
        except TelegramAPIError as exc:
            # Telegram hiccup: keep it listed, every change checks again anyway.
            log.warning("Admin check in chat %s failed: %r", gid, exc)
            chats.append((gid, title))
            continue
        if status in ADMIN_STATUSES:
            chats.append((gid, title))
        else:
            await db.remove_manager(gid, user)
    return chats


async def chats_view(bot: Bot, user: int, lang: str) -> dict:
    chats = await my_chats(bot, user)
    return {"text": t(lang, "my_chats" if chats else "my_chats_empty"), "reply_markup": chats_keyboard(chats, lang)}


@router.message(Command("groups"), F.chat.type == "private")
async def show_chats(message: Message):
    _, lang = await profile(message)
    await screens.send(message, "settings", **await chats_view(message.bot, message.from_user.id, lang))


@router.callback_query(F.data == "groups:list")
async def list_chats(callback: CallbackQuery):
    if not in_private(callback):  # the list is personal, never shown in a group
        await callback.answer()
        return
    _, lang = await profile(callback)
    await screens.edit(callback.message, **await chats_view(callback.bot, callback.from_user.id, lang))
    await callback.answer()
