import logging

from aiogram import F, Router
from aiogram.exceptions import TelegramAPIError
from aiogram.filters import JOIN_TRANSITION, LEAVE_TRANSITION, ChatMemberUpdatedFilter
from aiogram.types import ChatMemberUpdated, Message

import db
import screens
from commands import set_chat_commands
from handlers.common import ADMIN_STATUSES, member_status
from i18n import detect_lang, t
from keyboards.menu import campus_keyboard

log = logging.getLogger(__name__)
router = Router()
router.my_chat_member.filter(F.chat.type.in_({"group", "supergroup"}))


@router.my_chat_member(ChatMemberUpdatedFilter(JOIN_TRANSITION))
async def added_to_group(event: ChatMemberUpdated):
    chat = event.chat.id
    row = await db.get_user(chat)
    if row:
        campus, lang = row
    else:
        # The group starts in the language of whoever added the bot.
        campus, lang = None, detect_lang(event.from_user.language_code)
        await db.add_user(chat, lang)
    log.info("Added to group %s by user %s", chat, event.from_user.id)
    await remember_adder(event)
    await screens.send_to(event.bot, chat, "hero", t(lang, "welcome_group"))
    if campus:
        await event.bot.send_message(chat, t(lang, "welcome_back_group", campus=campus))
    else:
        await screens.send_to(event.bot, chat, "location", t(lang, "pick_campus_group"), reply_markup=campus_keyboard())


async def remember_adder(event: ChatMemberUpdated) -> None:
    """Whoever added the bot can manage the group from their DM, if they are one of its admins."""
    try:
        status = await member_status(event.bot, event.chat.id, event.from_user.id)
    except TelegramAPIError as exc:
        log.warning("Admin check in chat %s failed: %r", event.chat.id, exc)
        return
    if status in ADMIN_STATUSES:
        await db.add_manager(event.chat.id, event.from_user.id, getattr(event.chat, "title", None))


@router.my_chat_member(ChatMemberUpdatedFilter(LEAVE_TRANSITION))
async def removed_from_group(event: ChatMemberUpdated):
    await db.set_subscribed(event.chat.id, False)
    await db.forget_managers(event.chat.id)
    log.info("Removed from group %s, daily menu off", event.chat.id)


@router.message(F.migrate_from_chat_id)
async def group_upgraded(message: Message):
    await db.move_chat(message.migrate_from_chat_id, message.chat.id)
    # Telegram's per-chat command menus don't move with the group.
    if restricted := await db.get_admin_commands(message.chat.id):
        await set_chat_commands(message.bot, message.chat.id, restricted)
    log.info("Group %s became supergroup %s", message.migrate_from_chat_id, message.chat.id)
