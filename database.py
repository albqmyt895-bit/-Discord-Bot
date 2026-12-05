import json
import os
import aiosqlite

DB_PATH = "data/bot.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS ticket_settings (
    guild_id INTEGER PRIMARY KEY,
    data TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS tickets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    guild_id INTEGER NOT NULL,
    channel_id INTEGER NOT NULL UNIQUE,
    user_id INTEGER NOT NULL,
    claimed_by INTEGER,
    status TEXT DEFAULT 'open',
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS bot_ratings (
    user_id INTEGER PRIMARY KEY,
    stars INTEGER NOT NULL,
    updated_at TEXT DEFAULT CURRENT_TIMESTAMP
);
"""

DEFAULT_TICKET = {
    "saved": False,
    "title": "الدعم الفني",
    "description": "اضغط على الزر لفتح تذكرة وفريق الدعم بيرد عليك بأقرب وقت.",
    "color": "#B3121B",
    "image": "",
    "category_id": 0,
    "log_channel_id": 0,
    "support_roles": [],
    "max_open": 1,
    "welcome": "يا هلا {user} 👋\nاكتب مشكلتك بالتفصيل وفريق الدعم بيرد عليك.",
    "panel_buttons": [{"label": "فتح تذكرة", "emoji": "🎫", "style": "primary"}],
    "inside_buttons": [{"type": "close", "label": "إغلاق", "emoji": "🔒", "style": "danger"}],
    "survey": [],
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
        try:
            await self.conn.execute("ALTER TABLE tickets ADD COLUMN claimed_by INTEGER")
        except aiosqlite.OperationalError:
            pass
        await self.conn.commit()

    async def close(self):
        if self.conn:
            await self.conn.close()

    # ---------- إعدادات التكت ----------
    async def get_ticket_settings(self, guild_id: int) -> dict:
        cur = await self.conn.execute(
            "SELECT data FROM ticket_settings WHERE guild_id = ?", (guild_id,))
        row = await cur.fetchone()
        data = {}
        if row:
            try:
                data = json.loads(row["data"])
            except ValueError:
                data = {}
        merged = json.loads(json.dumps(DEFAULT_TICKET))
        merged.update(data)
        return merged

    async def set_ticket_settings(self, guild_id: int, data: dict):
        await self.conn.execute(
            "INSERT INTO ticket_settings (guild_id, data) VALUES (?, ?) "
            "ON CONFLICT(guild_id) DO UPDATE SET data = excluded.data",
            (guild_id, json.dumps(data, ensure_ascii=False)))
        await self.conn.commit()

    # ---------- التذاكر ----------
    async def create_ticket(self, guild_id: int, channel_id: int, user_id: int) -> int:
        cur = await self.conn.execute(
            "INSERT INTO tickets (guild_id, channel_id, user_id) VALUES (?, ?, ?)",
            (guild_id, channel_id, user_id))
        await self.conn.commit()
        return cur.lastrowid

    async def get_ticket(self, channel_id: int) -> dict | None:
        cur = await self.conn.execute(
            "SELECT * FROM tickets WHERE channel_id = ?", (channel_id,))
        row = await cur.fetchone()
        return dict(row) if row else None

    async def get_open_tickets(self, guild_id: int, user_id: int) -> list[dict]:
        cur = await self.conn.execute(
            "SELECT * FROM tickets WHERE guild_id = ? AND user_id = ? AND status = 'open'",
            (guild_id, user_id))
        return [dict(r) for r in await cur.fetchall()]

    async def close_ticket(self, channel_id: int):
        await self.conn.execute(
            "UPDATE tickets SET status = 'closed' WHERE channel_id = ?", (channel_id,))
        await self.conn.commit()

    async def claim_ticket(self, channel_id: int, user_id: int):
        await self.conn.execute(
            "UPDATE tickets SET claimed_by = ? WHERE channel_id = ?", (user_id, channel_id))
        await self.conn.commit()

    # ---------- تقييم البوت ----------
    async def set_rating(self, user_id: int, stars: int):
        await self.conn.execute(
            "INSERT INTO bot_ratings (user_id, stars) VALUES (?, ?) "
            "ON CONFLICT(user_id) DO UPDATE SET stars = excluded.stars, "
            "updated_at = CURRENT_TIMESTAMP",
            (user_id, stars))
        await self.conn.commit()

    async def get_rating(self, user_id: int) -> int:
        cur = await self.conn.execute(
            "SELECT stars FROM bot_ratings WHERE user_id = ?", (user_id,))
        row = await cur.fetchone()
        return row["stars"] if row else 0

    async def rating_stats(self) -> tuple[float, int]:
        cur = await self.conn.execute("SELECT AVG(stars), COUNT(*) FROM bot_ratings")
        avg, cnt = await cur.fetchone()
        return (avg or 0.0, cnt or 0)
