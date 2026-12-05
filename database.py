import copy
import hashlib
import json
import os
import re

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
    status TEXT DEFAULT 'open',
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS bot_ratings (
    user_id INTEGER PRIMARY KEY,
    stars INTEGER NOT NULL,
    updated_at TEXT DEFAULT CURRENT_TIMESTAMP
);
"""

MIGRATIONS = [
    "ALTER TABLE tickets ADD COLUMN claimed_by INTEGER",
    "ALTER TABLE tickets ADD COLUMN number INTEGER DEFAULT 0",
    "ALTER TABLE tickets ADD COLUMN ttype TEXT",
    "ALTER TABLE tickets ADD COLUMN closed_by INTEGER",
]

STY = {"primary", "secondary", "success", "danger"}

DEFAULT_TICKET = {
    "title": "الدعم الفني",
    "description": "اضغط على الزر لفتح تذكرة وفريق الدعم بيرد عليك بأقرب وقت.",
    "color": "#B3121B",
    "image": "",
    "category_id": 0,
    "log_channel_id": 0,
    "support_roles": [],
    "max_open": 1,
    "info": (
        "📋 معلومات التذكرة\n"
        "صاحب التكت: {user}\n"
        "نوع التكت: {type}\n"
        "المسؤول: {staff}\n"
        "الحالة: {status}\n"
        "وقت الإنشاء: {time}"
    ),
    "panel_buttons": [
        {"id": "d3f4a1b2", "label": "فتح تذكرة", "emoji": "🎫",
         "style": "primary", "survey": []}
    ],
    "inside": {
        "claim": {"label": "استلام", "emoji": "✋", "style": "success", "on": True},
        "close": {"label": "إغلاق", "emoji": "🔒", "style": "danger", "on": True},
        "add": {"label": "إضافة عضو", "emoji": "➕", "style": "secondary", "on": False},
        "remove": {"label": "إزالة عضو", "emoji": "➖", "style": "secondary", "on": False},
        "mention": {"label": "منشن الإدارة", "emoji": "🔔", "style": "primary", "on": False},
    },
}


def _int(v, default=0) -> int:
    try:
        return int(v)
    except (TypeError, ValueError):
        return default


def normalize(data: dict) -> dict:
    base = copy.deepcopy(DEFAULT_TICKET)
    for k in ("title", "description", "image", "info"):
        if isinstance(data.get(k), str) and (data[k] or k in ("description", "image")):
            base[k] = data[k]
    if isinstance(data.get("color"), str) and re.fullmatch(r"#[0-9a-fA-F]{6}", data["color"]):
        base["color"] = data["color"]
    base["category_id"] = _int(data.get("category_id"))
    base["log_channel_id"] = _int(data.get("log_channel_id"))
    base["max_open"] = max(1, min(5, _int(data.get("max_open"), 1)))
    sr = data.get("support_roles")
    if isinstance(sr, list):
        base["support_roles"] = [int(x) for x in sr if str(x).isdigit()][:10]

    pbs = data.get("panel_buttons")
    if isinstance(pbs, list) and pbs:
        out = []
        for i, b in enumerate(pbs[:6]):
            if not isinstance(b, dict):
                continue
            label = str(b.get("label") or "فتح تذكرة")[:80]
            bid = b.get("id")
            if not (isinstance(bid, str) and re.fullmatch(r"[a-f0-9]{8}", bid)):
                bid = hashlib.md5(f"{i}:{label}".encode()).hexdigest()[:8]
            sv = b.get("survey")
            out.append({
                "id": bid, "label": label,
                "emoji": str(b.get("emoji") or ""),
                "style": b.get("style") if b.get("style") in STY else "primary",
                "survey": [str(q)[:45] for q in sv][:5] if isinstance(sv, list) else [],
            })
        if out:
            base["panel_buttons"] = out

    ins = data.get("inside")
    if isinstance(ins, dict):
        for kind, cur in base["inside"].items():
            o = ins.get(kind)
            if isinstance(o, dict):
                for k in ("label", "emoji", "style", "on"):
                    if k in o:
                        cur[k] = o[k]
            if cur["style"] not in STY:
                cur["style"] = "secondary"
    base["inside"]["claim"]["on"] = True
    base["inside"]["close"]["on"] = True
    return base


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
        for m in MIGRATIONS:
            try:
                await self.conn.execute(m)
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
        return normalize(data if isinstance(data, dict) else {})

    async def set_ticket_settings(self, guild_id: int, data: dict):
        await self.conn.execute(
            "INSERT INTO ticket_settings (guild_id, data) VALUES (?, ?) "
            "ON CONFLICT(guild_id) DO UPDATE SET data = excluded.data",
            (guild_id, json.dumps(data, ensure_ascii=False)))
        await self.conn.commit()

    # ---------- التذاكر ----------
    async def next_ticket_number(self, guild_id: int) -> int:
        cur = await self.conn.execute(
            "SELECT COALESCE(MAX(number), 0) + 1 FROM tickets WHERE guild_id = ?",
            (guild_id,))
        return (await cur.fetchone())[0]

    async def create_ticket(self, guild_id: int, channel_id: int, user_id: int,
                            number: int, ttype: str) -> int:
        cur = await self.conn.execute(
            "INSERT INTO tickets (guild_id, channel_id, user_id, number, ttype) "
            "VALUES (?, ?, ?, ?, ?)",
            (guild_id, channel_id, user_id, number, ttype))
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

    async def close_ticket(self, channel_id: int, closed_by: int | None = None):
        await self.conn.execute(
            "UPDATE tickets SET status = 'closed', closed_by = ? WHERE channel_id = ?",
            (closed_by, channel_id))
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
