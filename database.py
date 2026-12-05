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
"""

ALLOWED = {
    "ticket_config": {
        "channel_id", "category_id", "support_role_id",
        "title", "description", "color", "image_url", "button_label",
    },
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

    async def get_config(self, table: str, guild_id: int) -> dict:
        if table not in ALLOWED:
            raise ValueError("جدول غير معروف")
        cur = await self.conn.execute(
            f"SELECT * FROM {table} WHERE guild_id = ?", (guild_id,))
        row = await cur.fetchone()
        if row is None:
            await self.conn.execute(
                f"INSERT INTO {table} (guild_id) VALUES (?)", (guild_id,))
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
            (*fields.values(), guild_id))
        await self.conn.commit()
