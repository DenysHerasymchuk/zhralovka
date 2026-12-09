"""Managing a group's settings from a private chat with the bot."""
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError, TelegramMigrateToChat
from aiogram.methods import GetChatMember

import db
from commands import GROUP_ADMIN_COMMANDS
from handlers import chats, groups, notify, settings
from handlers.common import CONTROLLED_COMMANDS, split_target
from i18n import LANGS, TEXTS
from keyboards.menu import (
    access_keyboard,
    campus_keyboard,
    chats_keyboard,
    language_keyboard,
    notify_days_keyboard,
    settings_keyboard,
)
from tests.helpers import GROUP, HandlerTestCase, bot, callback, fsm, group_callback, group_message, message, sent_text

OTHER = -100456


def dm_callback(data, status="administrator"):
    """A tap in user 42's DM, with Telegram reporting status for them in any group."""
    cb = callback(data)
    cb.bot = cb.message.bot = bot(status)
    return cb


def dm_message(text, status="administrator"):
    msg = message(text)
    msg.bot = bot(status)
    return msg


def api_error(cls, chat=GROUP, **kwargs):
    return cls(GetChatMember(chat_id=chat, user_id=42), "nope", **kwargs)


def edited_text(cb) -> str:
    return cb.message.edit_text.await_args.args[0]


def edited_buttons(cb) -> list[str]:
    markup = cb.message.edit_text.await_args.kwargs["reply_markup"]
    return [b.callback_data for row in markup.inline_keyboard for b in row]


class RemoteSettingsTest(HandlerTestCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        await db.add_user(GROUP, "uk")
        await db.set_campus(GROUP, "Geel")
        await db.add_manager(GROUP, 42, "Lunch & co")

    async def test_admin_changes_the_group_and_not_their_own_dm(self):
        cb = dm_callback(f"settings:prices:{GROUP}")
        await settings.toggle_prices(cb)
        self.assertTrue(await db.get_show_prices(GROUP))
        self.assertFalse(await db.get_show_prices(42))
        cb.bot.get_chat_member.assert_awaited_once_with(GROUP, 42)
        text = edited_text(cb)
        # Screen in the user's language, naming the group (escaped), showing the group's own language.
        self.assertIn("⚙️ Settings · <b>Lunch &amp; co</b>", text)
        self.assertIn("Language: <b>Українська</b>", text)
        self.assertIn("Campus: <b>Geel</b>", text)
        buttons = edited_buttons(cb)
        self.assertIn(f"settings:access:{GROUP}", buttons)
        self.assertEqual(buttons[-1], "groups:list")  # ⬅️ My chats
        cb.message.answer.assert_not_awaited()  # silent: nothing is sent anywhere

    async def test_non_admins_are_turned_away(self):
        for status in ("member", "left", "kicked", "restricted"):
            await db.add_manager(GROUP, 42)
            cb = dm_callback(f"settings:prices:{GROUP}", status)
            await settings.toggle_prices(cb)
            cb.answer.assert_awaited_once_with(TEXTS["en"]["admins_only"], show_alert=True)
            cb.message.edit_text.assert_not_awaited()
            self.assertFalse(await db.get_show_prices(GROUP), status)
            self.assertEqual(await db.managed_chats(42, 20), [], status)  # no longer offered

    async def test_unknown_group_gets_no_row_when_refused(self):
        cb = dm_callback(f"campus:Lier:{OTHER}", "left")
        await settings.save_campus(cb)
        self.assertIsNone(await db.get_user(OTHER))

    async def test_suffix_is_ignored_in_a_group(self):
        cb = group_callback(f"settings:prices:{OTHER}", admin=True)
        await settings.toggle_prices(cb)
        self.assertTrue(await db.get_show_prices(GROUP))
        self.assertIsNone(await db.get_user(OTHER))
        cb.bot.get_chat_member.assert_awaited_once_with(GROUP, 7)

    async def test_buttons_without_a_suffix_still_act_on_the_dm(self):
        cb = dm_callback("settings:prices")
        await settings.toggle_prices(cb)
        self.assertTrue(await db.get_show_prices(42))
        self.assertFalse(await db.get_show_prices(GROUP))
        cb.bot.get_chat_member.assert_not_awaited()
        self.assertIn("⚙️ <b>Settings</b>", edited_text(cb))

    async def test_remote_campus_change_returns_to_the_groups_settings(self):
        await db.add_user(OTHER, "en")
        await db.add_manager(OTHER, 42, "Fresh group")
        cb = dm_callback(f"campus:Lier:{OTHER}")
        await settings.save_campus(cb)  # first campus for that group
        self.assertEqual((await db.get_user(OTHER))[0], "Lier")
        cb.message.delete.assert_not_awaited()
        cb.message.answer.assert_not_awaited()
        self.assertIn("Fresh group", edited_text(cb))

    async def test_remote_campus_picker_carries_the_suffix(self):
        cb = dm_callback(f"settings:campus:{GROUP}")
        await settings.ask_campus_from_settings(cb)
        self.assertEqual(edited_text(cb), TEXTS["en"]["pick_campus_group"])
        self.assertIn(f"campus:Geel:{GROUP}", edited_buttons(cb))

    async def test_remote_language_change_sends_no_keyboard(self):
        cb = dm_callback(f"lang:nl:{GROUP}")
        await settings.save_lang(cb)
        self.assertEqual((await db.get_user(GROUP))[1], "nl")
        self.assertEqual((await db.get_user(42))[1], "en")
        cb.message.answer.assert_not_awaited()
        self.assertIn("Language: <b>Nederlands</b>", edited_text(cb))  # still in the user's English

    async def test_remote_language_picker_marks_the_groups_language(self):
        cb = dm_callback(f"settings:lang:{GROUP}")
        await settings.ask_lang_from_settings(cb)
        markup = cb.message.edit_text.await_args.kwargs["reply_markup"]
        marked = [row[0] for row in markup.inline_keyboard if row[0].text.startswith("✅")]
        self.assertEqual([b.callback_data for b in marked], [f"lang:uk:{GROUP}"])
        self.assertIn("Lunch &amp; co", edited_text(cb))

    async def test_remote_access_toggle_updates_the_groups_menus(self):
        cb = dm_callback(f"settings:access:{GROUP}")
        await settings.show_access(cb)
        self.assertIn(f"access:week:{GROUP}", edited_buttons(cb))

        cb = dm_callback(f"access:week:{GROUP}")
        await settings.toggle_access(cb)
        self.assertEqual(await db.get_admin_commands(GROUP), {"week"})
        scopes = {c.kwargs["scope"].chat_id for c in cb.bot.set_my_commands.await_args_list}
        self.assertEqual(scopes, {GROUP})
        admin_lists = [c.args[0] for c in cb.bot.set_my_commands.await_args_list if c.kwargs["scope"].type == "chat_administrators"]
        self.assertEqual([x.command for x in admin_lists[0]], list(GROUP_ADMIN_COMMANDS))

    async def test_access_screen_in_a_dm_without_a_group_does_nothing(self):
        cb = dm_callback("settings:access")
        await settings.show_access(cb)
        cb.message.edit_text.assert_not_awaited()

    async def test_remote_days_and_subscription(self):
        cb = dm_callback(f"settings:subscribe:{GROUP}")
        await notify.subscribe_from_settings(cb)
        self.assertTrue((await db.get_notify(GROUP))[0])
        self.assertFalse((await db.get_notify(42))[0])
        self.assertIn(f"settings:days:{GROUP}", edited_buttons(cb))

        cb = dm_callback(f"ndays:2:{GROUP}")
        await notify.toggle_day(cb)
        self.assertEqual((await db.get_notify(GROUP))[2], "0134")
        self.assertIn(f"ndays:done:{GROUP}", edited_buttons(cb))

    async def test_remote_time_prompt_saves_to_the_group(self):
        state = fsm()
        cb = dm_callback(f"settings:time:{GROUP}")
        await notify.ask_time(cb, state)
        state.set_state.assert_awaited_once_with(notify.NotifyForm.time)
        state.set_data.assert_awaited_once_with({"target": GROUP})
        self.assertIn("post it in Lunch &amp; co", cb.message.answer.await_args.args[0])

        reply = dm_message("9:30")
        await notify.save_time(reply, fsm({"target": GROUP}))
        self.assertEqual((await db.get_notify(GROUP))[1], "09:30")
        self.assertEqual((await db.get_notify(42))[1], "11:00")
        self.assertIn("Lunch &amp; co at 09:30", sent_text(reply))
        reply.bot.get_chat_member.assert_awaited_once_with(GROUP, 42)  # checked again on the reply

    async def test_lost_admin_rights_block_the_time_reply(self):
        state = fsm({"target": GROUP})
        reply = dm_message("9:30", status="member")
        await notify.save_time(reply, state)
        state.clear.assert_awaited_once()
        self.assertEqual((await db.get_notify(GROUP))[1], "11:00")
        self.assertEqual(sent_text(reply), TEXTS["en"]["admins_only"])

    async def test_local_time_prompt_clears_a_leftover_target(self):
        state = fsm()
        await notify.ask_time(dm_callback("settings:time"), state)
        state.set_data.assert_awaited_once_with({})

    async def test_bot_gone_from_the_group(self):
        cb = dm_callback(f"settings:prices:{GROUP}")
        cb.bot.get_chat_member = AsyncMock(side_effect=api_error(TelegramForbiddenError))
        await settings.toggle_prices(cb)
        cb.answer.assert_awaited_once_with(TEXTS["en"]["group_gone"], show_alert=True)
        self.assertFalse(await db.get_show_prices(GROUP))
        self.assertEqual(await db.managed_chats(42, 20), [])

    async def test_group_upgraded_to_supergroup(self):
        new = -100777
        cb = dm_callback(f"settings:prices:{GROUP}")
        cb.bot.get_chat_member = AsyncMock(side_effect=api_error(TelegramMigrateToChat, migrate_to_chat_id=new))
        await settings.toggle_prices(cb)
        cb.answer.assert_awaited_once_with(TEXTS["en"]["group_moved"], show_alert=True)
        self.assertIsNone(await db.get_user(GROUP))
        self.assertEqual(await db.get_user(new), ("Geel", "uk"))
        self.assertEqual(await db.managed_chats(42, 20), [(new, "Lunch & co")])
        self.assertFalse(await db.get_show_prices(new))

    async def test_open_from_the_list_and_back(self):
        cb = dm_callback(f"settings:open:{GROUP}")
        await settings.open_settings(cb)
        self.assertIn("Lunch &amp; co", edited_text(cb))

        cb = dm_callback("settings:open")
        await settings.open_settings(cb)
        self.assertIn("⚙️ <b>Settings</b>", edited_text(cb))
        self.assertEqual(edited_buttons(cb)[-1], "groups:list")  # 👥 My chats
        cb.bot.get_chat_member.assert_not_awaited()


class MyChatsTest(HandlerTestCase):
    async def test_list_keeps_only_groups_still_managed(self):
        for gid, title in ((GROUP, "Admins here"), (OTHER, "Demoted"), (-100789, "Bot kicked"), (-100790, "Gone")):
            await db.add_user(gid, "en")
            await db.add_manager(gid, 42, title)
        failures = {
            -100789: api_error(TelegramForbiddenError, -100789),
            -100790: api_error(TelegramBadRequest, -100790),
        }

        async def get_chat_member(chat, user):
            if chat in failures:
                raise failures[chat]
            return SimpleNamespace(status="creator" if chat == GROUP else "member")

        cb = callback("groups:list")
        cb.bot = cb.message.bot = MagicMock(get_chat_member=AsyncMock(side_effect=get_chat_member))
        await chats.list_chats(cb)
        self.assertEqual(edited_text(cb), TEXTS["en"]["my_chats"])
        self.assertEqual(edited_buttons(cb), [f"settings:open:{GROUP}", "settings:open"])
        self.assertEqual(await db.managed_chats(42, 20), [(GROUP, "Admins here")])

    async def test_empty_list_explains_how_to_add_a_group(self):
        msg = dm_message("/groups")
        await chats.show_chats(msg)
        self.assertEqual(msg.answer_photo.await_args.kwargs["caption"], TEXTS["en"]["my_chats_empty"])

    async def test_list_never_opens_in_a_group(self):
        cb = group_callback("groups:list", admin=True)
        await chats.list_chats(cb)
        cb.message.edit_text.assert_not_awaited()

    async def test_list_is_capped(self):
        for i in range(chats.MAX_CHATS + 5):
            await db.add_user(-1000 - i, "en")
            await db.add_manager(-1000 - i, 42, f"Group {i:02}")
        b = bot("administrator")
        self.assertEqual(len(await chats.my_chats(b, 42)), chats.MAX_CHATS)
        self.assertEqual(b.get_chat_member.await_count, chats.MAX_CHATS)


class RegistryTest(HandlerTestCase):
    def joined(self, status):
        event = MagicMock()
        event.chat = SimpleNamespace(id=GROUP, type="supergroup", title="Lunch club")
        event.from_user = SimpleNamespace(id=7, language_code="en")
        event.bot = bot(status)
        return event

    async def test_bot_added_by_an_admin_registers_them(self):
        await groups.added_to_group(self.joined("administrator"))
        self.assertEqual(await db.managed_chats(7, 20), [(GROUP, "Lunch club")])

    async def test_bot_added_by_a_member_registers_nobody(self):
        await groups.added_to_group(self.joined("member"))
        self.assertEqual(await db.managed_chats(7, 20), [])

    async def test_admin_opening_settings_in_the_group_registers_them(self):
        msg = group_message("/settings", admin=True)
        msg.chat.title = "Lunch club"
        await settings.show_settings(msg)
        self.assertEqual(await db.managed_chats(7, 20), [(GROUP, "Lunch club")])
        # The group's own settings screen has no My chats button.
        markup = msg.answer_photo.await_args.kwargs["reply_markup"]
        self.assertNotIn("groups:list", [b.callback_data for row in markup.inline_keyboard for b in row])

    async def test_title_follows_renames(self):
        msg = group_message("/settings", admin=True)
        msg.chat.title = "Old name"
        await settings.show_settings(msg)
        msg = group_message("/settings", admin=True)
        msg.chat.title = "New name"
        await settings.show_settings(msg)
        self.assertEqual(await db.managed_chats(7, 20), [(GROUP, "New name")])

    async def test_member_opening_settings_registers_nobody(self):
        await settings.show_settings(group_message("/settings"))
        self.assertEqual(await db.managed_chats(7, 20), [])

    async def test_removing_the_bot_forgets_the_groups_admins(self):
        await db.add_manager(GROUP, 7)
        await db.add_manager(OTHER, 7)
        await groups.removed_from_group(self.joined("left"))
        self.assertEqual(await db.managed_chats(7, 20), [(OTHER, None)])

    async def test_supergroup_upgrade_carries_the_admins(self):
        old = -42
        await db.add_user(old, "en")
        await db.add_manager(old, 7, "Lunch club")
        await db.add_manager(old, 8)
        await db.move_chat(old, GROUP)
        self.assertEqual(await db.managed_chats(7, 20), [(GROUP, "Lunch club")])
        self.assertEqual(await db.managed_chats(8, 20), [(GROUP, "Lunch club")])


class CallbackDataTest(unittest.TestCase):
    GID = -1009999999999

    def test_split_target(self):
        self.assertEqual(split_target("settings:prices:-100123"), ("settings:prices", -100123))
        self.assertEqual(split_target("ndays:3"), ("ndays:3", None))
        self.assertEqual(split_target("ndays:3:-5"), ("ndays:3", -5))
        self.assertEqual(split_target("campus:De Nayer"), ("campus:De Nayer", None))
        self.assertEqual(split_target("settings:open"), ("settings:open", None))

    def test_every_button_fits_telegrams_64_bytes(self):
        sfx = f":{self.GID}"
        markups = [chats_keyboard([(self.GID, "x" * 200)], "en")]
        for lang in LANGS:
            markups += [
                settings_keyboard(lang, True, True, group=True, suffix=sfx, my_chats=True),
                campus_keyboard("Geel", sfx),
                language_keyboard(lang, sfx),
                access_keyboard(CONTROLLED_COMMANDS, set(), lang, sfx),
                notify_days_keyboard("01234", lang, sfx),
            ]
        data = [b.callback_data for m in markups for row in m.inline_keyboard for b in row]
        self.assertIn(f"settings:subscribe{sfx}", data)
        for d in data:
            self.assertLessEqual(len(d.encode()), 64, d)
            if d.endswith(sfx):
                self.assertEqual(split_target(d)[1], self.GID)


if __name__ == "__main__":
    unittest.main()
