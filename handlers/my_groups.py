"""👥 My groups: the groups a user manages, so they can change those groups' settings from their DM."""
import logging

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramAPIError, TelegramBadRequest, TelegramForbiddenError, TelegramMigrateToChat
from aiogram.filters import Command
from aiogram.types import CallbackQuery, Message

import db
import screens
from handlers.common import ADMIN_STATUSES, in_private, member_status, profile
from i18n import t
from keyboards.menu import groups_keyboard

log = logging.getLogger(__name__)
router = Router()

# The list shows at most MAX_GROUPS groups. Each candidate costs a call to Telegram, so one look at the list
# checks at most MAX_CHECKS of them, even if many turn out to be stale.
MAX_GROUPS = 20
MAX_CHECKS = 40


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


async def my_groups(bot: Bot, user: int) -> list[tuple[int, str | None]]:
    """Groups the bot saw this user manage, checked now: ones they no longer manage or the bot left are dropped."""
    found: dict[int, str | None] = {}  # a migrated group can turn up twice under its new id
    for gid, title in await db.managed_chats(user, MAX_CHECKS):
        if len(found) == MAX_GROUPS:
            break
        try:
            gid, status = await _status(bot, gid, user)
        except TelegramAPIError as exc:
            # Telegram hiccup: keep it listed, every change checks again anyway.
            log.warning("Admin check in chat %s failed: %r", gid, exc)
            found.setdefault(gid, title)
            continue
        if status in ADMIN_STATUSES:
            found.setdefault(gid, title)
        else:
            await db.remove_manager(gid, user)
    return list(found.items())


async def groups_view(bot: Bot, user: int, lang: str) -> dict:
    groups = await my_groups(bot, user)
    return {"text": t(lang, "my_groups" if groups else "my_groups_empty"), "reply_markup": groups_keyboard(groups, lang)}


@router.message(Command("groups"), F.chat.type == "private")
async def show_groups(message: Message):
    _, lang = await profile(message)
    await screens.send(message, "settings", **await groups_view(message.bot, message.from_user.id, lang))


@router.callback_query(F.data == "groups:list")
async def list_groups(callback: CallbackQuery):
    if not in_private(callback):  # the list is personal, never shown in a group
        await callback.answer()
        return
    _, lang = await profile(callback)
    await screens.edit(callback.message, **await groups_view(callback.bot, callback.from_user.id, lang))
    await callback.answer()
