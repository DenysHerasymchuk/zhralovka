import unittest
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError, TelegramMigrateToChat, TelegramRetryAfter

import db
import notifier
from menu.models import DAYS, Dish, Week
from config import TIMEZONE
from screens import NO_PREVIEW
from tests.helpers import TUESDAY, WEEK, HandlerTestCase

# Tuesday 11:00 and the Tuesday midnight before it, Brussels time.
TUESDAY_11 = datetime(2026, 10, 13, 11, 0, tzinfo=TIMEZONE)
TUESDAY_MIDNIGHT = datetime(2026, 10, 13, 0, 0, tzinfo=TIMEZONE)


class SendDueTest(HandlerTestCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.bot = MagicMock()
        self.bot.send_photo = AsyncMock(return_value=SimpleNamespace(message_id=500, photo=None))
        self.bot.send_message = AsyncMock(return_value=SimpleNamespace(message_id=600))
        self.bot.delete_message = AsyncMock()
        patcher = patch("notifier.SEND_INTERVAL", 0)
        patcher.start()
        self.addCleanup(patcher.stop)

    async def subscribe(self, user_id, campus, lang="en", hhmm="11:00", days="01234", full=True):
        """Full menus by default, so the photo path stays covered; the short ones have their own tests."""
        await db.add_user(user_id, lang)
        await db.set_campus(user_id, campus)
        await db.set_subscribed(user_id, True)
        await db.set_notify_time(user_id, hhmm)
        await db.set_notify_days(user_id, days)
        await db.set_full_daily(user_id, full)

    async def test_sends_to_each_subscriber_fetching_each_campus_once(self):
        await self.subscribe(1, "Geel")
        await self.subscribe(2, "Geel", "nl")
        await self.subscribe(3, "Lier")
        fetch = AsyncMock(return_value=WEEK)
        with patch("notifier.fetch_week", fetch):
            sent = await notifier.send_due(self.bot, TUESDAY,"11:00")
        self.assertEqual(sent, 3)
        self.assertEqual(sorted(c.args[0] for c in fetch.await_args_list), ["Geel", "Lier"])
        dutch = next(c for c in self.bot.send_photo.await_args_list if c.args[0] == 2)
        self.assertIn("<b>Dinsdag</b>", dutch.kwargs["caption"])
        self.assertEqual(dutch.args[1].path.stem, "daily")
        self.assertEqual([b.callback_data for b in dutch.kwargs["reply_markup"].inline_keyboard[0]], ["nav:0", "nav:2"])
        self.assertNotIn("€", dutch.kwargs["caption"])

    async def test_only_users_due_this_minute_and_day(self):
        await self.subscribe(1, "Geel", hhmm="09:30")
        await self.subscribe(2, "Geel", hhmm="11:00")
        await self.subscribe(3, "Geel", hhmm="09:30", days="024")
        fetch = AsyncMock(return_value=WEEK)
        with patch("notifier.fetch_week", fetch):
            self.assertEqual(await notifier.send_due(self.bot, TUESDAY,"09:30"), 1)
        self.assertEqual(self.bot.send_photo.await_args.args[0], 1)

    async def test_nobody_due_skips_fetching(self):
        await self.subscribe(1, "Geel")
        fetch = AsyncMock(return_value=WEEK)
        with patch("notifier.fetch_week", fetch):
            self.assertEqual(await notifier.send_due(self.bot, TUESDAY,"08:00"), 0)
        fetch.assert_not_awaited()

    async def test_empty_day_sends_nothing(self):
        await self.subscribe(1, "Geel")
        empty = Week("Geel", WEEK.start, {day: [] for day in DAYS})
        with patch("notifier.fetch_week", AsyncMock(return_value=empty)):
            self.assertEqual(await notifier.send_due(self.bot, TUESDAY,"11:00"), 0)
        self.bot.send_photo.assert_not_awaited()

    async def test_last_weeks_menu_is_not_sent(self):
        await self.subscribe(1, "Geel")
        with patch("notifier.fetch_week", AsyncMock(return_value=WEEK)):
            self.assertEqual(await notifier.send_due(self.bot, TUESDAY + timedelta(days=7), "11:00"), 0)
        self.bot.send_photo.assert_not_awaited()

    async def test_blocked_user_is_unsubscribed(self):
        await self.subscribe(1, "Geel")
        self.bot.send_photo.side_effect = TelegramForbiddenError(MagicMock(), "bot was blocked by the user")
        with patch("notifier.fetch_week", AsyncMock(return_value=WEEK)):
            self.assertEqual(await notifier.send_due(self.bot, TUESDAY,"11:00"), 0)
        self.assertFalse((await db.get_notify(1))[0])


    async def send_at(self, moment: datetime) -> int:
        with patch("notifier.fetch_week", AsyncMock(return_value=WEEK)):
            return await notifier.send_due(self.bot, moment.date(), moment.strftime("%H:%M"))

    async def test_ghost_mode_off_stores_and_deletes_nothing(self):
        await self.subscribe(1, "Geel")
        self.assertEqual(await self.send_at(TUESDAY_11), 1)
        self.assertIsNone(await db.get_last_daily(1))
        self.assertEqual(await notifier.delete_stale(self.bot, TUESDAY_11 + timedelta(days=1)), 0)
        self.bot.delete_message.assert_not_awaited()

    async def test_ghost_mode_remembers_the_daily_menu(self):
        await self.subscribe(1, "Geel")
        await db.set_ghost_mode(1, True)
        await self.send_at(TUESDAY_11)
        self.assertEqual(await db.get_last_daily(1), (500, int(TUESDAY_11.timestamp())))

    async def test_midnight_deletes_yesterdays_menu(self):
        await self.subscribe(1, "Geel")
        await db.set_ghost_mode(1, True)
        await self.send_at(TUESDAY_11)
        self.assertEqual(await notifier.delete_stale(self.bot, TUESDAY_MIDNIGHT + timedelta(days=1)), 1)
        self.bot.delete_message.assert_awaited_once_with(1, 500)
        self.assertIsNone(await db.get_last_daily(1))

    async def test_late_start_still_deletes_yesterdays_menu(self):
        await self.subscribe(1, "Geel")
        await db.set_ghost_mode(1, True)
        await self.send_at(TUESDAY_11)
        # The bot was down over midnight and came back on Wednesday at 00:05.
        await notifier.delete_stale(self.bot, TUESDAY_MIDNIGHT + timedelta(days=1, minutes=5))
        self.bot.delete_message.assert_awaited_once_with(1, 500)

    async def test_todays_menu_is_not_deleted(self):
        await self.subscribe(1, "Geel")
        await db.set_ghost_mode(1, True)
        await self.send_at(TUESDAY_11)
        self.assertEqual(await notifier.delete_stale(self.bot, TUESDAY_11.replace(hour=23, minute=59)), 0)
        self.bot.delete_message.assert_not_awaited()
        self.assertIsNotNone(await db.get_last_daily(1))

    async def test_failed_delete_still_forgets_the_message(self):
        await self.subscribe(1, "Geel")
        await db.set_ghost_mode(1, True)
        await self.send_at(TUESDAY_11)
        self.bot.delete_message.side_effect = TelegramBadRequest(MagicMock(), "message to delete not found")
        await notifier.delete_stale(self.bot, TUESDAY_MIDNIGHT + timedelta(days=1))
        self.assertIsNone(await db.get_last_daily(1))

    async def test_second_menu_on_the_same_day_replaces_the_first(self):
        await self.subscribe(1, "Geel")
        await db.set_ghost_mode(1, True)
        await self.send_at(TUESDAY_11)
        self.bot.send_photo.return_value = SimpleNamespace(message_id=501, photo=None)
        await db.set_notify_time(1, "12:00")
        await self.send_at(TUESDAY_11.replace(hour=12))
        self.bot.delete_message.assert_awaited_once_with(1, 500)
        self.assertEqual((await db.get_last_daily(1))[0], 501)

    async def test_upgraded_group_menu_is_remembered_under_the_new_id(self):
        await self.subscribe(-1, "Geel")
        await db.set_ghost_mode(-1, True)
        sent = SimpleNamespace(message_id=700, photo=None)
        self.bot.send_photo.side_effect = [TelegramMigrateToChat(MagicMock(), "migrated", -100), sent]
        await self.send_at(TUESDAY_11)
        self.assertEqual(self.bot.send_photo.await_args.args[0], -100)
        self.assertEqual((await db.get_last_daily(-100))[0], 700)
        self.assertIsNone(await db.get_last_daily(-1))


    async def test_short_menu_is_the_hot_meal_as_bare_text(self):
        await self.subscribe(1, "Geel", full=False)
        week = Week("Geel", WEEK.start, {day: WEEK.days[day] + [
            Dish("Suggestion", "Suggestie", "Fish of the day", "Vis van de dag"),
            Dish("Salad bar", "Saladbar", "Caesar salad", "Caesarsalade"),
        ] for day in DAYS})
        with patch("notifier.fetch_week", AsyncMock(return_value=week)):
            self.assertEqual(await notifier.send_due(self.bot, TUESDAY, "11:00"), 1)
        self.bot.send_photo.assert_not_awaited()
        call = self.bot.send_message.await_args
        self.assertEqual(call.args[0], 1)
        text = call.args[1]
        self.assertIn("<b>Tuesday</b>", text)
        self.assertIn("Tuesday pasta", text)
        self.assertIn("Fish of the day", text)
        self.assertNotIn("Leek soup", text)
        self.assertNotIn("Caesar salad", text)
        self.assertNotIn("reply_markup", call.kwargs)
        self.assertEqual(call.kwargs["link_preview_options"], NO_PREVIEW)

    async def test_new_subscribers_get_the_short_menu(self):
        await db.add_user(1, "en")
        await db.set_campus(1, "Geel")
        await db.set_subscribed(1, True)
        self.assertEqual(await self.send_at(TUESDAY_11), 1)
        self.bot.send_photo.assert_not_awaited()
        self.bot.send_message.assert_awaited_once()

    async def test_short_and_full_subscribers_each_get_their_own(self):
        await self.subscribe(1, "Geel", full=False)
        await self.subscribe(2, "Geel", full=True)
        self.assertEqual(await self.send_at(TUESDAY_11), 2)
        self.assertEqual([c.args[0] for c in self.bot.send_message.await_args_list], [1])
        full = self.bot.send_photo.await_args
        self.assertEqual(full.args[0], 2)
        self.assertIn("Leek soup", full.kwargs["caption"])
        self.assertEqual([b.callback_data for b in full.kwargs["reply_markup"].inline_keyboard[0]], ["nav:0", "nav:2"])

    async def test_no_hot_meal_sends_the_full_menu_instead(self):
        await self.subscribe(1, "Geel", full=False)
        soup_only = Week("Geel", WEEK.start, {day: WEEK.days[day][:1] for day in DAYS})
        with patch("notifier.fetch_week", AsyncMock(return_value=soup_only)):
            self.assertEqual(await notifier.send_due(self.bot, TUESDAY, "11:00"), 1)
        self.bot.send_message.assert_not_awaited()
        self.assertIn("Leek soup", self.bot.send_photo.await_args.kwargs["caption"])
        self.assertFalse(await db.get_full_daily(1))  # only for that day

    async def test_ghost_mode_remembers_the_short_menu(self):
        await self.subscribe(1, "Geel", full=False)
        await db.set_ghost_mode(1, True)
        await self.send_at(TUESDAY_11)
        self.assertEqual(await db.get_last_daily(1), (600, int(TUESDAY_11.timestamp())))
        await notifier.delete_stale(self.bot, TUESDAY_MIDNIGHT + timedelta(days=1))
        self.bot.delete_message.assert_awaited_once_with(1, 600)

    async def test_upgraded_group_short_menu_follows_the_new_id(self):
        await self.subscribe(-1, "Geel", full=False)
        await db.set_ghost_mode(-1, True)
        sent = SimpleNamespace(message_id=800)
        self.bot.send_message.side_effect = [TelegramMigrateToChat(MagicMock(), "migrated", -100), sent]
        self.assertEqual(await self.send_at(TUESDAY_11), 1)
        self.assertEqual([c.args[0] for c in self.bot.send_message.await_args_list], [-1, -100])
        self.bot.send_photo.assert_not_awaited()
        self.assertFalse(await db.get_full_daily(-100))
        self.assertEqual((await db.get_last_daily(-100))[0], 800)
        self.assertIsNone(await db.get_last_daily(-1))

    async def test_bookkeeping_error_does_not_stop_other_chats(self):
        await self.subscribe(1, "Geel")
        await self.subscribe(2, "Geel")
        await db.set_ghost_mode(1, True)
        with patch("notifier.db.set_last_daily", AsyncMock(side_effect=[RuntimeError("database is locked"), None])):
            self.assertEqual(await self.send_at(TUESDAY_11), 2)
        self.assertEqual(sorted(c.args[0] for c in self.bot.send_photo.await_args_list), [1, 2])

    async def test_rate_limited_delete_is_retried_next_tick(self):
        await self.subscribe(1, "Geel")
        await db.set_ghost_mode(1, True)
        await self.send_at(TUESDAY_11)
        self.bot.delete_message.side_effect = TelegramRetryAfter(MagicMock(), "flood", 5)
        await notifier.delete_stale(self.bot, TUESDAY_MIDNIGHT + timedelta(days=1))
        self.assertEqual(await db.get_last_daily(1), (500, int(TUESDAY_11.timestamp())))
        self.bot.delete_message.side_effect = None
        await notifier.delete_stale(self.bot, TUESDAY_MIDNIGHT + timedelta(days=1, minutes=1))
        self.assertIsNone(await db.get_last_daily(1))

    async def test_2359_menu_survives_until_the_midnight_tick(self):
        await self.subscribe(1, "Geel", hhmm="23:59")
        await db.set_ghost_mode(1, True)
        late = TUESDAY_11.replace(hour=23, minute=59)
        await self.send_at(late)  # the run itself may spill past midnight; the tick time counts
        self.assertEqual(await db.get_last_daily(1), (500, int(late.timestamp())))
        self.assertEqual(await notifier.delete_stale(self.bot, late), 0)
        self.assertEqual(await notifier.delete_stale(self.bot, TUESDAY_MIDNIGHT + timedelta(days=1)), 1)

    async def test_cleanup_across_the_switch_to_winter_time(self):
        # Brussels leaves summer time on Sunday 25 October 2026 at 03:00.
        await db.set_campus(1, "Geel")
        await db.set_subscribed(1, True)
        await db.set_ghost_mode(1, True)
        await db.set_last_daily(1, 10, int(datetime(2026, 10, 24, 11, 0, tzinfo=TIMEZONE).timestamp()))
        self.assertEqual(await notifier.delete_stale(self.bot, datetime(2026, 10, 24, 23, 59, tzinfo=TIMEZONE)), 0)
        sunday_midnight = datetime(2026, 10, 25, 0, 0, tzinfo=TIMEZONE)
        self.assertEqual(await notifier.delete_stale(self.bot, sunday_midnight), 1)
        self.bot.delete_message.assert_awaited_once_with(1, 10)

        # A message sent on the 25th after midnight (and after the clocks went back) is kept that day.
        await db.set_last_daily(1, 11, int(datetime(2026, 10, 25, 11, 0, tzinfo=TIMEZONE).timestamp()))
        self.assertEqual(await notifier.delete_stale(self.bot, datetime(2026, 10, 25, 23, 59, tzinfo=TIMEZONE)), 0)
        self.assertEqual(await notifier.delete_stale(self.bot, datetime(2026, 10, 26, 0, 0, tzinfo=TIMEZONE)), 1)


class RunTest(HandlerTestCase):
    async def test_cleanup_runs_on_weekends_before_the_weekend_skip(self):
        saturday = datetime(2026, 10, 17, 0, 0, 30, tzinfo=TIMEZONE)
        stop = RuntimeError("stop")
        fake_datetime = MagicMock(now=MagicMock(return_value=saturday))
        with patch("notifier.asyncio.sleep", AsyncMock(side_effect=[None, stop])), \
                patch("notifier.datetime", fake_datetime), \
                patch("notifier.delete_stale", AsyncMock()) as delete_stale, \
                patch("notifier.send_due", AsyncMock()) as send_due:
            with self.assertRaises(RuntimeError):
                await notifier.run(MagicMock())
        delete_stale.assert_awaited_once()
        send_due.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()
