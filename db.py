import aiosqlite

from config import DB_PATH

DEFAULT_TIME, DEFAULT_DAYS = "11:00", "01234"

# Added after the first release; init() adds any that an older database lacks.
LATER_COLUMNS = {
    "subscribed": "INTEGER NOT NULL DEFAULT 0",
    "notify_time": f"TEXT NOT NULL DEFAULT '{DEFAULT_TIME}'",
    "notify_days": f"TEXT NOT NULL DEFAULT '{DEFAULT_DAYS}'",
    "show_prices": "INTEGER NOT NULL DEFAULT 0",
    # Space-separated commands only a group's admins may use; empty means all open.
    "admin_commands": "TEXT NOT NULL DEFAULT ''",
    # Ghost mode: the daily menu is deleted at midnight. last_daily_* is the message to delete
    # and when it was sent (unix time); both stay empty unless ghost mode is on.
    "ghost_mode": "INTEGER NOT NULL DEFAULT 0",
    "last_daily_id": "INTEGER",
    "last_daily_at": "INTEGER",
    # A group's name, kept so its admins can pick it from a list in their DMs.
    "title": "TEXT",
    # The daily menu's style: 0 sends only the hot meal as text (the default, existing chats included),
    # 1 the whole day with its picture and day buttons.
    "full_daily": "INTEGER NOT NULL DEFAULT 0",
}


# One row per chat: a private chat's id is the user's id, a group's id is negative.
# The column is still called user_id from before groups were supported.


async def init(path=DB_PATH) -> None:
    global DB_PATH
    DB_PATH = path
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "CREATE TABLE IF NOT EXISTS users ("
            " user_id INTEGER PRIMARY KEY,"
            " campus TEXT,"
            " lang TEXT NOT NULL DEFAULT 'en')"
        )
        async with db.execute("PRAGMA table_info(users)") as cursor:
            existing = {row[1] for row in await cursor.fetchall()}
        for column, definition in LATER_COLUMNS.items():
            if column not in existing:
                await db.execute(f"ALTER TABLE users ADD COLUMN {column} {definition}")
        await db.execute(
            "CREATE TABLE IF NOT EXISTS translations ("
            " source TEXT NOT NULL,"
            " lang TEXT NOT NULL,"
            " text TEXT NOT NULL,"
            " PRIMARY KEY (source, lang))"
        )
        # Admins seen in each group. The Bot API can't list a user's groups, so this is the bot's own record.
        await db.execute(
            "CREATE TABLE IF NOT EXISTS chat_managers ("
            " chat_id INTEGER NOT NULL,"
            " user_id INTEGER NOT NULL,"
            " PRIMARY KEY (chat_id, user_id))"
        )
        await db.commit()


async def get_translations(sources: list[str], lang: str) -> dict[str, str]:
    if not sources:
        return {}
    marks = ", ".join("?" * len(sources))
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
            f"SELECT source, text FROM translations WHERE lang = ? AND source IN ({marks})", (lang, *sources)
        ) as cursor:
            return dict(await cursor.fetchall())


async def save_translations(pairs: dict[str, str], lang: str) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.executemany(
            "INSERT OR REPLACE INTO translations (source, lang, text) VALUES (?, ?, ?)",
            [(source, lang, text) for source, text in pairs.items()],
        )
        await db.commit()


async def get_user(chat_id: int) -> tuple[str | None, str] | None:
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
            "SELECT campus, lang FROM users WHERE user_id = ?", (chat_id,)
        ) as cursor:
            return await cursor.fetchone()


async def add_user(chat_id: int, lang: str) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT OR IGNORE INTO users (user_id, lang) VALUES (?, ?)", (chat_id, lang)
        )
        await db.commit()


async def move_chat(old_id: int, new_id: int) -> None:
    """Carry a group's settings over when Telegram upgrades it to a supergroup with a new id."""
    async with aiosqlite.connect(DB_PATH) as db:
        # Message ids belong to the old chat, so the new one can't delete them.
        await db.execute(
            "UPDATE OR IGNORE users SET user_id = ?, last_daily_id = NULL, last_daily_at = NULL WHERE user_id = ?",
            (new_id, old_id),
        )
        await db.execute("DELETE FROM users WHERE user_id = ?", (old_id,))
        await db.execute("UPDATE OR IGNORE chat_managers SET chat_id = ? WHERE chat_id = ?", (new_id, old_id))
        await db.execute("DELETE FROM chat_managers WHERE chat_id = ?", (old_id,))
        await db.commit()


async def _set(chat_id: int, column: str, value: str | int) -> None:
    # column comes from the callers below, never from user input
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            f"INSERT INTO users (user_id, {column}) VALUES (?, ?) "
            f"ON CONFLICT(user_id) DO UPDATE SET {column} = excluded.{column}",
            (chat_id, value),
        )
        await db.commit()


async def set_campus(chat_id: int, campus: str) -> None:
    await _set(chat_id, "campus", campus)


async def set_lang(chat_id: int, lang: str) -> None:
    await _set(chat_id, "lang", lang)


async def set_subscribed(chat_id: int, subscribed: bool) -> None:
    await _set(chat_id, "subscribed", int(subscribed))
    if not subscribed:
        await clear_last_daily(chat_id)  # the last menu stays in the chat


async def set_ghost_mode(chat_id: int, on: bool) -> None:
    await _set(chat_id, "ghost_mode", int(on))
    if not on:
        await clear_last_daily(chat_id)  # the last menu stays in the chat


async def get_ghost_mode(chat_id: int) -> bool:
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("SELECT ghost_mode FROM users WHERE user_id = ?", (chat_id,)) as cursor:
            row = await cursor.fetchone()
    return bool(row and row[0])


async def set_full_daily(chat_id: int, full: bool) -> None:
    await _set(chat_id, "full_daily", int(full))


async def get_full_daily(chat_id: int) -> bool:
    """Whether the daily menu is the full day rather than just the hot meal."""
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("SELECT full_daily FROM users WHERE user_id = ?", (chat_id,)) as cursor:
            row = await cursor.fetchone()
    return bool(row and row[0])


async def set_last_daily(chat_id: int, message_id: int, sent_at: int) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            # Only while ghost mode and the daily menu are still on: either may have been turned off mid-run.
            "UPDATE users SET last_daily_id = ?, last_daily_at = ?"
            " WHERE user_id = ? AND ghost_mode = 1 AND subscribed = 1",
            (message_id, sent_at, chat_id),
        )
        await db.commit()


async def get_last_daily(chat_id: int) -> tuple[int, int] | None:
    """(message_id, sent unix time) of the daily menu ghost mode will delete, if any."""
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
            "SELECT last_daily_id, last_daily_at FROM users WHERE user_id = ? AND last_daily_id IS NOT NULL",
            (chat_id,),
        ) as cursor:
            return await cursor.fetchone()


async def clear_last_daily(chat_id: int) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE users SET last_daily_id = NULL, last_daily_at = NULL WHERE user_id = ?", (chat_id,)
        )
        await db.commit()


async def stale_ghost_messages(before: int) -> list[tuple[int, int]]:
    """(chat_id, message_id) of daily menus sent before this unix time, for ghost mode to delete."""
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
            "SELECT user_id, last_daily_id FROM users"
            " WHERE last_daily_id IS NOT NULL AND last_daily_at < ?",
            (before,),
        ) as cursor:
            return await cursor.fetchall()


async def set_show_prices(chat_id: int, show: bool) -> None:
    await _set(chat_id, "show_prices", int(show))


async def get_show_prices(chat_id: int) -> bool:
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("SELECT show_prices FROM users WHERE user_id = ?", (chat_id,)) as cursor:
            row = await cursor.fetchone()
    return bool(row and row[0])


async def set_notify_time(chat_id: int, hhmm: str) -> None:
    await _set(chat_id, "notify_time", hhmm)


async def set_notify_days(chat_id: int, days: str) -> None:
    await _set(chat_id, "notify_days", days)


async def get_notify(chat_id: int) -> tuple[bool, str, str]:
    """(subscribed, "HH:MM", weekday digits like "01234")."""
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
            "SELECT subscribed, notify_time, notify_days FROM users WHERE user_id = ?", (chat_id,)
        ) as cursor:
            row = await cursor.fetchone()
    if not row:
        return False, DEFAULT_TIME, DEFAULT_DAYS
    return bool(row[0]), row[1], row[2]


async def subscribers_due(weekday: int, hhmm: str) -> list[tuple[int, str, str, int, int, int]]:
    """(chat_id, campus, lang, show_prices, ghost_mode, full_daily) for subscribers due at this weekday and minute."""
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
            "SELECT user_id, campus, lang, show_prices, ghost_mode, full_daily FROM users"
            " WHERE subscribed = 1 AND campus IS NOT NULL"
            " AND notify_time = ? AND instr(notify_days, ?) > 0",
            (hhmm, str(weekday)),
        ) as cursor:
            return await cursor.fetchall()


async def get_admin_commands(chat_id: int) -> set[str]:
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("SELECT admin_commands FROM users WHERE user_id = ?", (chat_id,)) as cursor:
            row = await cursor.fetchone()
    return set(row[0].split()) if row else set()


async def set_admin_commands(chat_id: int, commands: set[str]) -> None:
    await _set(chat_id, "admin_commands", " ".join(sorted(commands)))


async def add_manager(chat_id: int, user_id: int, title: str | None = None) -> None:
    """Remember an admin of a group, and the group's current name if known. Never creates a chat row."""
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("INSERT OR IGNORE INTO chat_managers (chat_id, user_id) VALUES (?, ?)", (chat_id, user_id))
        if title:
            await db.execute("UPDATE users SET title = ? WHERE user_id = ?", (title, chat_id))
        await db.commit()


async def remove_manager(chat_id: int, user_id: int) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("DELETE FROM chat_managers WHERE chat_id = ? AND user_id = ?", (chat_id, user_id))
        await db.commit()


async def forget_managers(chat_id: int) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("DELETE FROM chat_managers WHERE chat_id = ?", (chat_id,))
        await db.commit()


async def managed_chats(user_id: int, limit: int) -> list[tuple[int, str | None]]:
    """(chat_id, title) of groups this user was last seen managing, by name."""
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
            "SELECT m.chat_id, u.title FROM chat_managers m LEFT JOIN users u ON u.user_id = m.chat_id"
            " WHERE m.user_id = ? ORDER BY u.title COLLATE NOCASE, m.chat_id LIMIT ?",
            (user_id, limit),
        ) as cursor:
            return await cursor.fetchall()


async def get_title(chat_id: int) -> str | None:
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("SELECT title FROM users WHERE user_id = ?", (chat_id,)) as cursor:
            row = await cursor.fetchone()
    return row[0] if row else None
