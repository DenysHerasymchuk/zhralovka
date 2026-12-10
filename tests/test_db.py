import tempfile
import unittest
from pathlib import Path

import aiosqlite

import db


class DbTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        await db.init(Path(self.tmp.name) / "test.db")

    async def asyncTearDown(self):
        self.tmp.cleanup()

    async def test_unknown_user(self):
        self.assertIsNone(await db.get_user(1))

    async def test_add_user_keeps_existing_lang(self):
        await db.add_user(1, "nl")
        await db.add_user(1, "en")
        self.assertEqual(await db.get_user(1), (None, "nl"))

    async def test_set_campus_and_lang(self):
        await db.add_user(1, "en")
        await db.set_campus(1, "Geel")
        await db.set_lang(1, "nl")
        self.assertEqual(await db.get_user(1), ("Geel", "nl"))

    async def test_set_campus_overwrites(self):
        await db.set_campus(1, "Geel")
        await db.set_campus(1, "Lier")
        self.assertEqual(await db.get_user(1), ("Lier", "en"))

    async def test_admin_commands_round_trip(self):
        self.assertEqual(await db.get_admin_commands(-100), set())
        await db.set_admin_commands(-100, {"week", "prices"})
        self.assertEqual(await db.get_admin_commands(-100), {"week", "prices"})
        await db.set_admin_commands(-100, set())
        self.assertEqual(await db.get_admin_commands(-100), set())

    async def test_notify_defaults(self):
        self.assertEqual(await db.get_notify(1), (False, "11:00", "01234"))
        await db.add_user(1, "en")
        self.assertEqual(await db.get_notify(1), (False, "11:00", "01234"))

    async def test_notify_settings_round_trip(self):
        await db.set_subscribed(1, True)
        await db.set_notify_time(1, "09:30")
        await db.set_notify_days(1, "024")
        self.assertEqual(await db.get_notify(1), (True, "09:30", "024"))

    async def test_subscribers_due_matches_time_and_day(self):
        await db.set_campus(1, "Geel")
        await db.set_subscribed(1, True)
        await db.set_notify_time(1, "09:30")
        await db.set_notify_days(1, "024")
        self.assertEqual(await db.subscribers_due(2, "09:30"), [(1, "Geel", "en", 0, 0, 0)])
        self.assertEqual(await db.subscribers_due(1, "09:30"), [])  # Tuesday is off
        self.assertEqual(await db.subscribers_due(2, "11:00"), [])

    async def test_subscribers_due_skips_unsubscribed_and_campusless(self):
        await db.set_campus(1, "Geel")
        await db.set_subscribed(2, True)
        self.assertEqual(await db.subscribers_due(0, "11:00"), [])

    async def test_old_database_gets_new_columns(self):
        path = Path(self.tmp.name) / "old.db"
        async with aiosqlite.connect(path) as conn:
            await conn.execute("CREATE TABLE users (user_id INTEGER PRIMARY KEY, campus TEXT, lang TEXT NOT NULL DEFAULT 'en')")
            await conn.execute("INSERT INTO users VALUES (7, 'Lier', 'nl')")
            await conn.commit()
        await db.init(path)
        self.assertEqual(await db.get_user(7), ("Lier", "nl"))
        await db.set_subscribed(7, True)
        self.assertEqual(await db.subscribers_due(0, "11:00"), [(7, "Lier", "nl", 0, 0, 0)])
        self.assertFalse(await db.get_show_prices(7))
        self.assertFalse(await db.get_ghost_mode(7))
        self.assertFalse(await db.get_full_daily(7))  # existing subscribers get the short menu too
        self.assertIsNone(await db.get_last_daily(7))

    async def test_show_prices_round_trip(self):
        self.assertFalse(await db.get_show_prices(1))
        await db.set_show_prices(1, True)
        self.assertTrue(await db.get_show_prices(1))

    async def test_ghost_mode_round_trip(self):
        self.assertFalse(await db.get_ghost_mode(1))
        await db.set_ghost_mode(1, True)
        self.assertTrue(await db.get_ghost_mode(1))
        await db.set_campus(1, "Geel")
        await db.set_subscribed(1, True)
        self.assertEqual(await db.subscribers_due(0, "11:00"), [(1, "Geel", "en", 0, 1, 0)])

    async def test_full_daily_round_trip(self):
        self.assertFalse(await db.get_full_daily(1))  # short by default
        await db.set_full_daily(1, True)
        self.assertTrue(await db.get_full_daily(1))
        await db.set_campus(1, "Geel")
        await db.set_subscribed(1, True)
        self.assertEqual(await db.subscribers_due(0, "11:00"), [(1, "Geel", "en", 0, 0, 1)])
        await db.set_full_daily(1, False)
        self.assertFalse(await db.get_full_daily(1))

    async def test_existing_subscriber_row_gets_the_short_menu(self):
        # A database from before the setting, with a subscriber already in it.
        path = Path(self.tmp.name) / "before.db"
        old_columns = {k: v for k, v in db.LATER_COLUMNS.items() if k != "full_daily"}
        async with aiosqlite.connect(path) as conn:
            columns = "".join(f", {name} {definition}" for name, definition in old_columns.items())
            await conn.execute(f"CREATE TABLE users (user_id INTEGER PRIMARY KEY, campus TEXT, lang TEXT NOT NULL DEFAULT 'en'{columns})")
            await conn.execute("INSERT INTO users (user_id, campus, lang, subscribed, ghost_mode) VALUES (7, 'Geel', 'en', 1, 1)")
            await conn.commit()
        await db.init(path)
        self.assertFalse(await db.get_full_daily(7))
        self.assertEqual(await db.subscribers_due(0, "11:00"), [(7, "Geel", "en", 0, 1, 0)])

    async def test_last_daily_round_trip(self):
        await db.set_ghost_mode(1, True)
        await db.set_subscribed(1, True)
        self.assertIsNone(await db.get_last_daily(1))
        await db.set_last_daily(1, 555, 1_000)
        self.assertEqual(await db.get_last_daily(1), (555, 1_000))
        await db.clear_last_daily(1)
        self.assertIsNone(await db.get_last_daily(1))

    async def test_stale_ghost_messages_are_those_sent_before_the_cutoff(self):
        await db.set_last_daily(1, 10, 900)  # no row yet, so nothing is stored
        for chat in (1, 2, 3):
            await db.set_ghost_mode(chat, True)
            await db.set_subscribed(chat, True)
        await db.set_last_daily(1, 10, 900)
        await db.set_last_daily(2, 20, 1_100)
        self.assertEqual(await db.stale_ghost_messages(1_000), [(1, 10)])

    async def test_turning_ghost_mode_off_or_unsubscribing_forgets_the_message(self):
        await db.set_ghost_mode(1, True)
        await db.set_subscribed(1, True)
        await db.set_last_daily(1, 10, 900)
        await db.set_ghost_mode(1, False)
        self.assertIsNone(await db.get_last_daily(1))

        await db.set_ghost_mode(1, True)
        await db.set_last_daily(1, 11, 900)
        await db.set_subscribed(1, False)
        self.assertIsNone(await db.get_last_daily(1))
        self.assertTrue(await db.get_ghost_mode(1))  # the setting itself stays

    async def test_set_last_daily_needs_ghost_mode_and_subscription(self):
        await db.set_subscribed(1, True)
        await db.set_last_daily(1, 10, 900)  # ghost mode off
        self.assertIsNone(await db.get_last_daily(1))
        await db.set_ghost_mode(2, True)
        await db.add_user(2, "en")
        await db.set_last_daily(2, 20, 900)  # not subscribed
        self.assertIsNone(await db.get_last_daily(2))

    async def test_move_chat_keeps_ghost_mode_but_forgets_the_message(self):
        await db.set_ghost_mode(-1, True)
        await db.set_subscribed(-1, True)
        await db.set_last_daily(-1, 10, 900)
        await db.move_chat(-1, -100)
        self.assertTrue(await db.get_ghost_mode(-100))
        self.assertIsNone(await db.get_last_daily(-100))
        self.assertEqual(await db.stale_ghost_messages(10**10), [])


if __name__ == "__main__":
    unittest.main()
