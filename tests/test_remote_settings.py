"""Managing a group's settings from a private chat with the bot."""
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError, TelegramMigrateToChat, TelegramServerError
from aiogram.methods import GetChatMember

import db
from commands import GROUP_ADMIN_COMMANDS
from handlers import groups, menu, my_groups, notify, settings
from handlers.common import CONTROLLED_COMMANDS, split_target
from i18n import LANGS, TEXTS
from keyboards.menu import (
    access_keyboard,
    campus_keyboard,
    groups_keyboard,
    language_keyboard,
    notify_days_keyboard,
    settings_keyboard,
)
from tests.helpers import GROUP, TUESDAY, WEEK, HandlerTestCase, bot, callback, fsm, group_callback, group_message, message, sent_text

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
        self.assertEqual(buttons[-1], "groups:list")  # ⬅️ My groups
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
        self.assertEqual(edited_text(cb), "📍 <b>Pick the campus for Lunch &amp; co</b>")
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

    async def test_admin_of_a_chat_the_bot_never_joined_is_refused(self):
        # Telegram can say "administrator" for a channel or a group the bot isn't in; forged buttons must not
        # make it start a row (and a daily menu) for that chat.
        for data, handler in ((f"settings:subscribe:{OTHER}", notify.subscribe_from_settings),
                              (f"campus:Lier:{OTHER}", settings.save_campus),
                              (f"settings:open:{OTHER}", settings.open_settings)):
            cb = dm_callback(data)
            await handler(cb)
            cb.answer.assert_awaited_once_with(TEXTS["en"]["group_gone"], show_alert=True)
            cb.message.edit_text.assert_not_awaited()
        self.assertIsNone(await db.get_user(OTHER))

    async def test_telegram_hiccup_changes_nothing(self):
        cb = dm_callback(f"settings:prices:{GROUP}")
        cb.bot.get_chat_member = AsyncMock(side_effect=TelegramServerError(GetChatMember(chat_id=GROUP, user_id=42), "down"))
        await settings.toggle_prices(cb)
        cb.answer.assert_awaited_once_with(TEXTS["en"]["group_unreachable"], show_alert=True)
        self.assertFalse(await db.get_show_prices(GROUP))
        self.assertEqual(await db.managed_chats(42, 20), [(GROUP, "Lunch & co")])  # kept: it may be fine

    async def test_open_from_the_list_and_back(self):
        cb = dm_callback(f"settings:open:{GROUP}")
        await settings.open_settings(cb)
        self.assertIn("Lunch &amp; co", edited_text(cb))

        cb = dm_callback("settings:open")
        await settings.open_settings(cb)
        self.assertIn("⚙️ <b>Settings</b>", edited_text(cb))
        self.assertEqual(edited_buttons(cb)[-1], "groups:list")  # 👥 My groups
        cb.bot.get_chat_member.assert_not_awaited()

    async def test_admin_switches_the_groups_ghost_mode_from_their_dm(self):
        await db.set_subscribed(GROUP, True)
        cb = dm_callback(f"settings:ghost:{GROUP}")
        await notify.toggle_ghost(cb)
        self.assertTrue(await db.get_ghost_mode(GROUP))
        self.assertFalse(await db.get_ghost_mode(42))
        cb.bot.get_chat_member.assert_awaited_once_with(GROUP, 42)
        self.assertIn("👻", edited_text(cb))
        self.assertIn(f"settings:ghost:{GROUP}", edited_buttons(cb))
        cb.answer.assert_awaited_once_with(TEXTS["en"]["ghost_on_hint"])
        cb.message.answer.assert_not_awaited()

    async def test_admin_switches_the_groups_daily_style_from_their_dm(self):
        await db.set_subscribed(GROUP, True)
        cb = dm_callback(f"settings:style:{GROUP}")
        await notify.toggle_daily_style(cb)
        self.assertTrue(await db.get_full_daily(GROUP))
        self.assertFalse(await db.get_full_daily(42))
        cb.bot.get_chat_member.assert_awaited_once_with(GROUP, 42)
        self.assertNotIn("✂️", edited_text(cb))
        self.assertIn(f"settings:style:{GROUP}", edited_buttons(cb))
        cb.message.answer.assert_not_awaited()


# Every settings button that can carry a group suffix, with its handler and whether it takes FSM state.
SUFFIXED = (
    ("settings:open", settings.open_settings, False),
    ("settings:campus", settings.ask_campus_from_settings, False),
    ("campus:Lier", settings.save_campus, False),
    ("settings:lang", settings.ask_lang_from_settings, False),
    ("lang:nl", settings.save_lang, False),
    ("settings:prices", settings.toggle_prices, False),
    ("settings:access", settings.show_access, False),
    ("access:week", settings.toggle_access, False),
    ("access:done", settings.toggle_access, False),
    ("settings:subscribe", notify.subscribe_from_settings, False),
    ("settings:time", notify.ask_time, True),
    ("settings:days", notify.ask_days, False),
    ("ndays:2", notify.toggle_day, False),
    ("ndays:done", notify.toggle_day, False),
    ("settings:ghost", notify.toggle_ghost, False),
    ("settings:style", notify.toggle_daily_style, False),
)


class RemoteLockoutTest(HandlerTestCase):
    async def snapshot(self):
        return (await db.get_user(GROUP), await db.get_notify(GROUP), await db.get_show_prices(GROUP),
                await db.get_admin_commands(GROUP), await db.get_ghost_mode(GROUP), await db.get_full_daily(GROUP))

    async def test_members_can_press_nothing_from_their_dm(self):
        await db.add_user(GROUP, "uk")
        await db.set_campus(GROUP, "Geel")
        await db.set_subscribed(GROUP, True)
        before = await self.snapshot()
        for data, handler, takes_state in SUFFIXED:
            with self.subTest(data):
                cb = dm_callback(f"{data}:{GROUP}", "member")
                state = fsm()
                await handler(cb, state) if takes_state else await handler(cb)
                cb.answer.assert_awaited_once_with(TEXTS["en"]["admins_only"], show_alert=True)
                cb.message.edit_text.assert_not_awaited()
                cb.message.answer.assert_not_awaited()
                cb.bot.set_my_commands.assert_not_awaited()
                state.set_state.assert_not_awaited()
                self.assertEqual(await self.snapshot(), before)


class MyGroupsTest(HandlerTestCase):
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
        await my_groups.list_groups(cb)
        self.assertEqual(edited_text(cb), TEXTS["en"]["my_groups"])
        self.assertEqual(edited_buttons(cb), [f"settings:open:{GROUP}", "settings:open"])
        self.assertEqual(await db.managed_chats(42, 20), [(GROUP, "Admins here")])

    async def test_empty_list_explains_how_to_add_a_group(self):
        msg = dm_message("/groups")
        await my_groups.show_groups(msg)
        self.assertEqual(msg.answer_photo.await_args.kwargs["caption"], TEXTS["en"]["my_groups_empty"])

    async def test_list_never_opens_in_a_group(self):
        cb = group_callback("groups:list", admin=True)
        await my_groups.list_groups(cb)
        cb.message.edit_text.assert_not_awaited()

    async def register(self, count):
        for i in range(count):
            await db.add_user(-1000 - i, "en")
            await db.add_manager(-1000 - i, 42, f"Group {i:02}")

    async def test_list_is_capped(self):
        await self.register(my_groups.MAX_GROUPS + 5)
        b = bot("administrator")
        self.assertEqual(len(await my_groups.my_groups(b, 42)), my_groups.MAX_GROUPS)
        self.assertEqual(b.get_chat_member.await_count, my_groups.MAX_GROUPS)

    async def test_cap_counts_groups_left_after_pruning(self):
        await self.register(30)
        stale = {-1000 - i for i in range(10)}  # "Group 00".."Group 09" sort first

        async def get_chat_member(chat, user):
            return SimpleNamespace(status="member" if chat in stale else "administrator")

        b = MagicMock(get_chat_member=AsyncMock(side_effect=get_chat_member))
        found = await my_groups.my_groups(b, 42)
        self.assertEqual(len(found), my_groups.MAX_GROUPS)
        self.assertFalse(stale & {gid for gid, _ in found})

    async def test_checks_stop_at_the_ceiling(self):
        await self.register(my_groups.MAX_CHECKS + 10)
        b = bot("member")
        self.assertEqual(await my_groups.my_groups(b, 42), [])
        self.assertEqual(b.get_chat_member.await_count, my_groups.MAX_CHECKS)

    async def test_migrated_group_is_listed_once(self):
        old = -42
        await db.add_user(GROUP, "en")
        await db.add_manager(GROUP, 42, "B new")
        await db.add_user(old, "en")
        await db.add_manager(old, 42, "A old")  # sorts first, then turns out to be GROUP

        async def get_chat_member(chat, user):
            if chat == old:
                raise api_error(TelegramMigrateToChat, old, migrate_to_chat_id=GROUP)
            return SimpleNamespace(status="administrator")

        b = MagicMock(get_chat_member=AsyncMock(side_effect=get_chat_member))
        found = await my_groups.my_groups(b, 42)
        self.assertEqual([gid for gid, _ in found], [GROUP])

    async def test_telegram_hiccup_keeps_the_group_listed(self):
        await db.add_user(GROUP, "en")
        await db.add_manager(GROUP, 42, "Lunch club")
        b = MagicMock(get_chat_member=AsyncMock(side_effect=TelegramServerError(GetChatMember(chat_id=GROUP, user_id=42), "down")))
        self.assertEqual(await my_groups.my_groups(b, 42), [(GROUP, "Lunch club")])
        self.assertEqual(await db.managed_chats(42, 20), [(GROUP, "Lunch club")])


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
        # The group's own settings screen has no My groups button.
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

    async def test_admin_using_a_restricted_command_is_not_registered(self):
        # Only settings actions register admins, not every admin check.
        await db.set_campus(GROUP, "Geel")
        await db.set_admin_commands(GROUP, {"today"})
        msg = group_message("/today", admin=True)
        with patch("handlers.menu.today", return_value=TUESDAY), \
             patch("handlers.menu.fetch_week", AsyncMock(return_value=WEEK)):
            await menu.show_today(msg)
        msg.answer_photo.assert_awaited_once()
        self.assertEqual(await db.managed_chats(7, 20), [])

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
        markups = [groups_keyboard([(self.GID, "x" * 200)], "en")]
        for lang in LANGS:
            markups += [
                settings_keyboard(lang, True, True, group=True, ghost=True, suffix=sfx, my_groups=True),
                campus_keyboard("Geel", sfx),
                language_keyboard(lang, sfx),
                access_keyboard(CONTROLLED_COMMANDS, set(), lang, sfx),
                notify_days_keyboard("01234", lang, sfx),
            ]
        data = [b.callback_data for m in markups for row in m.inline_keyboard for b in row]
        self.assertIn(f"settings:subscribe{sfx}", data)
        self.assertIn(f"settings:ghost{sfx}", data)
        self.assertIn(f"settings:style{sfx}", data)
        for d in data:
            self.assertLessEqual(len(d.encode()), 64, d)
            if d.endswith(sfx):
                self.assertEqual(split_target(d)[1], self.GID)


if __name__ == "__main__":
    unittest.main()
