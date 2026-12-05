import os
import aiosqlite

DB_PATH = "data/bot.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS ticket_config (
    guild_id INTEGER PRIMARY KEY,
    channel_id INTEGER,
    category_id INTEGER,
    support_role_id INTEGER,
    title TEXT DEFAULT 'الدعم الفني',
    description TEXT DEFAULT 'اضغط على الزر لفتح تذكرة',
    color INTEGER DEFAULT 5793266,
    image_url TEXT,
    button_label TEXT DEFAULT 'فتح تذكرة'
);

CREATE TABLE IF NOT EXISTS tickets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    guild_id INTEGER NOT NULL,
    channel_id INTEGER NOT NULL UNIQUE,
    user_id INTEGER NOT NULL,
    status TEXT DEFAULT 'open',
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS welcome_config (
    guild_id INTEGER PRIMARY KEY,
    channel_id INTEGER,
    message TEXT DEFAULT 'أهلاً {user} في {server}!',
    image_url TEXT,
    color INTEGER DEFAULT 5793266,
    enabled INTEGER DEFAULT 1
);

CREATE TABLE IF NOT EXISTS mod_config (
    guild_id INTEGER PRIMARY KEY,
    log_channel_id INTEGER
);

CREATE TABLE IF NOT EXISTS cases (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    guild_id INTEGER NOT NULL,
    case_no INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    mod_id INTEGER NOT NULL,
    action TEXT NOT NULL,
    reason TEXT,
    duration TEXT,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (guild_id, case_no)
);
"""

ALLOWED = {
    "ticket_config": {
        "channel_id", "category_id", "support_role_id",
        "title", "description", "color", "image_url", "button_label",
    },
    "welcome_config": {
        "channel_id", "message", "image_url", "color", "enabled",
    },
    "mod_config": {"log_channel_id"},
}


class Database:
    def __init__(self, path: str = DB_PATH):
        self.path = path
        self.conn: aiosqlite.Connection | None = None

    async def connect(self):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        self.conn = await aiosqlite.connect(self.path)
        self.conn.row_factory = aiosqlite.Row
        await self.conn.execute("PRAGMA journal_mode=WAL")
        await self.conn.executescript(SCHEMA)
        await self.conn.commit()

    async def close(self):
        if self.conn:
            await self.conn.close()

    # ---------- إعدادات عامة ----------
    async def get_config(self, table: str, guild_id: int) -> dict:
        if table not in ALLOWED:
            raise ValueError("جدول غير معروف")
        cur = await self.conn.execute(
            f"SELECT * FROM {table} WHERE guild_id = ?", (guild_id,)
        )
        row = await cur.fetchone()
        if row is None:
            await self.conn.execute(
                f"INSERT INTO {table} (guild_id) VALUES (?)", (guild_id,)
            )
            await self.conn.commit()
            return await self.get_config(table, guild_id)
        return dict(row)

    async def set_config(self, table: str, guild_id: int, **fields):
        if table not in ALLOWED:
            raise ValueError("جدول غير معروف")
        bad = set(fields) - ALLOWED[table]
        if bad:
            raise ValueError(f"أعمدة غير مسموحة: {bad}")
        if not fields:
            return
        await self.get_config(table, guild_id)
        cols = ", ".join(f"{k} = ?" for k in fields)
        await self.conn.execute(
            f"UPDATE {table} SET {cols} WHERE guild_id = ?",
            (*fields.values(), guild_id),
        )
        await self.conn.commit()

    # ---------- القضايا ----------
    async def add_case(self, guild_id, user_id, mod_id, action,
                       reason, duration=None) -> int:
        cur = await self.conn.execute(
            "SELECT COALESCE(MAX(case_no), 0) + 1 FROM cases WHERE guild_id = ?",
            (guild_id,),
        )
        case_no = (await cur.fetchone())[0]
        await self.conn.execute(
            "INSERT INTO cases (guild_id, case_no, user_id, mod_id, action, reason, duration) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (guild_id, case_no, user_id, mod_id, action, reason, duration),
        )
        await self.conn.commit()
        return case_no

    async def get_case(self, guild_id: int, case_no: int) -> dict | None:
        cur = await self.conn.execute(
            "SELECT * FROM cases WHERE guild_id = ? AND case_no = ?",
            (guild_id, case_no),
        )
        row = await cur.fetchone()
        return dict(row) if row else None

    async def get_user_cases(self, guild_id: int, user_id: int,
                             limit: int = 100) -> list[dict]:
        cur = await self.conn.execute(
            "SELECT * FROM cases WHERE guild_id = ? AND user_id = ? "
            "ORDER BY case_no DESC LIMIT ?",
            (guild_id, user_id, limit),
        )
        return [dict(r) for r in await cur.fetchall()]

    # ---------- التذاكر ----------
    async def create_ticket(self, guild_id: int, channel_id: int, user_id: int) -> int:
        cur = await self.conn.execute(
            "INSERT INTO tickets (guild_id, channel_id, user_id) VALUES (?, ?, ?)",
            (guild_id, channel_id, user_id),
        )
        await self.conn.commit()
        return cur.lastrowid

    async def get_ticket(self, channel_id: int) -> dict | None:
        cur = await self.conn.execute(
            "SELECT * FROM tickets WHERE channel_id = ?", (channel_id,)
        )
        row = await cur.fetchone()
        return dict(row) if row else None

    async def count_open_tickets(self, guild_id: int, user_id: int) -> int:
        cur = await self.conn.execute(
            "SELECT COUNT(*) FROM tickets "
            "WHERE guild_id = ? AND user_id = ? AND status = 'open'",
            (guild_id, user_id),
        )
        return (await cur.fetchone())[0]

    async def close_ticket(self, channel_id: int):
        await self.conn.execute(
            "UPDATE tickets SET status = 'closed' WHERE channel_id = ?",
            (channel_id,),
        )
        await self.conn.commit()
