import logging
import re
from dataclasses import dataclass

from aiogram import Bot, F
from aiogram.exceptions import TelegramAPIError, TelegramBadRequest, TelegramForbiddenError, TelegramMigrateToChat
from aiogram.types import CallbackQuery, Chat, Message, ReplyKeyboardMarkup

import db
from i18n import detect_lang, t
from keyboards.menu import main_keyboard

log = logging.getLogger(__name__)

ADMIN_STATUSES = {"creator", "administrator"}
# Commands a group's admins can keep to themselves. Settings-type commands are always admins-only.
CONTROLLED_COMMANDS = ("today", "shortm", "week", "prices", "help")
# Buttons under a message follow the rule of the command that posted it.
BUTTON_COMMANDS = {"nav": "today", "day": "week", "hot": "shortm", "prices": "prices"}


def _chat(event: Message | CallbackQuery) -> Chat | None:
    if isinstance(event, CallbackQuery):
        return event.message.chat if event.message else None
    return event.chat


def chat_id(event: Message | CallbackQuery) -> int:
    """The chat whose settings apply: the DM itself, or the group a button was tapped in."""
    chat = _chat(event)
    return chat.id if chat else event.from_user.id


def in_group(event: Message | CallbackQuery) -> bool:
    chat = _chat(event)
    return chat is not None and chat.type in ("group", "supergroup")


def in_private(event: Message | CallbackQuery) -> bool:
    chat = _chat(event)
    return chat is not None and chat.type == "private"


def reply_keyboard(event: Message | CallbackQuery, lang: str) -> ReplyKeyboardMarkup | None:
    """The bottom menu for DMs. Groups never get one: it would pop up for every member."""
    return None if in_group(event) else main_keyboard(lang)


def campus_prompt(event: Message | CallbackQuery, lang: str) -> str:
    return t(lang, "pick_campus_group" if in_group(event) else "pick_campus")


async def profile(event: Message | CallbackQuery) -> tuple[str | None, str]:
    """(campus, lang) of the event's chat, registering the chat on first contact."""
    cid = chat_id(event)
    row = await db.get_user(cid)
    if row:
        return row
    lang = detect_lang(event.from_user.language_code)
    await db.add_user(cid, lang)
    log.info("New chat %s, lang=%s", cid, lang)
    return None, lang


async def tell(event: Message | CallbackQuery, text: str) -> None:
    """A popup for a button tap, a reply for a message."""
    if isinstance(event, CallbackQuery):
        await event.answer(text, show_alert=True)
    else:
        await event.answer(text)


async def member_status(bot: Bot, chat: int, user: int) -> str:
    """The user's status in the chat, straight from Telegram. Raises TelegramAPIError if it can't tell."""
    return (await bot.get_chat_member(chat, user)).status


async def is_admin(event: Message | CallbackQuery, register: bool = False) -> bool:
    """Anyone may change a DM's settings; in a group only its admins may.

    register: remember an admin who passes, so the group is offered to them in their DMs under 👥 My groups.
    Only settings actions do this, not every admin-only menu command.
    """
    if not in_group(event):
        return True
    chat = _chat(event)
    sender_chat = getattr(event, "sender_chat", None)
    if sender_chat is not None and sender_chat.id == chat.id:
        return True  # an anonymous admin, posting as the group
    try:
        status = await member_status(event.bot, chat.id, event.from_user.id)
    except TelegramAPIError as exc:
        log.warning("Admin check in chat %s failed: %r", chat.id, exc)
        return False
    if status not in ADMIN_STATUSES:
        return False
    if register:
        await db.add_manager(chat.id, event.from_user.id, getattr(chat, "title", None))
    return True


async def admin_only(event: Message | CallbackQuery, lang: str) -> bool:
    """True if the sender may change this chat's settings; otherwise tells them why not."""
    if await is_admin(event, register=True):
        return True
    await tell(event, t(lang, "admins_only"))
    return False


async def may_use(event: Message | CallbackQuery, command: str, lang: str) -> bool:
    """False, after telling the member, if this group has kept the command to its admins."""
    if not in_group(event) or command not in await db.get_admin_commands(chat_id(event)):
        return True
    if await is_admin(event):
        return True
    await tell(event, t(lang, "command_admins_only", command=command))
    return False


def button_command(callback: CallbackQuery) -> str:
    return BUTTON_COMMANDS[callback.data.partition(":")[0]]


# Settings buttons in a DM can act on a group the user manages: their callback_data ends in ":<group id>".
# Group ids are negative, which keeps the suffix apart from values such as "ndays:3".
_TARGET_SUFFIX = re.compile(r"^(.*):(-\d+)$")


def split_target(data: str) -> tuple[str, int | None]:
    """("settings:prices", -100123) for "settings:prices:-100123"; (data, None) without a suffix."""
    match = _TARGET_SUFFIX.match(data)
    return (match[1], int(match[2])) if match else (data, None)


def action(*names: str):
    """Matches callback_data that is one of names, with or without a group suffix."""
    return F.data.func(lambda data: split_target(data)[0] in names)


def action_prefix(prefix: str):
    return F.data.func(lambda data: split_target(data)[0].startswith(prefix))


@dataclass
class Target:
    """The chat a settings action changes, and how to talk about it."""
    cid: int
    campus: str | None
    lang: str  # language of the screen: the user's own when they manage a group from their DM
    chat_lang: str  # the target chat's own language setting
    remote: bool = False
    title: str | None = None

    @property
    def group(self) -> bool:
        return self.cid < 0  # group chat ids are negative, user ids positive

    @property
    def suffix(self) -> str:
        """Appended to callback_data so the next tap acts on the same group."""
        return f":{self.cid}" if self.remote else ""

    @property
    def name(self) -> str:
        return self.title or str(self.cid)


async def target(event: Message | CallbackQuery, gid: int | None = None) -> Target | None:
    """The chat to change, or None after telling the user why they can't.

    Without gid (or outside a DM) that's the event's own chat, as before. With gid, the user is managing a group
    from their DM: Telegram is asked every time whether they are still its admin and the bot still in it.
    """
    if gid is None or not in_private(event):
        campus, lang = await profile(event)
        if not await admin_only(event, lang):
            return None
        return Target(chat_id(event), campus, lang, lang)

    _, lang = await profile(event)  # the user's own DM
    user = event.from_user.id
    try:
        status = await member_status(event.bot, gid, user)
    except TelegramMigrateToChat as moved:
        await db.move_chat(gid, moved.migrate_to_chat_id)
        await tell(event, t(lang, "group_moved"))
        return None
    except (TelegramForbiddenError, TelegramBadRequest) as exc:
        log.info("Group %s is out of reach for user %s: %r", gid, user, exc)
        await db.remove_manager(gid, user)
        await tell(event, t(lang, "group_gone"))
        return None
    except TelegramAPIError as exc:
        log.warning("Admin check in chat %s failed: %r", gid, exc)
        await tell(event, t(lang, "group_unreachable"))
        return None
    if status not in ADMIN_STATUSES:
        await db.remove_manager(gid, user)
        await tell(event, t(lang, "admins_only"))
        return None

    row = await db.get_user(gid)
    if row is None:
        # Not a chat the bot was ever added to (a channel, or a forged button): nothing to manage.
        await db.remove_manager(gid, user)
        await tell(event, t(lang, "group_gone"))
        return None
    return Target(gid, row[0], lang, row[1], remote=True, title=await db.get_title(gid))
