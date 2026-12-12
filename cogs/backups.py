import asyncio
import json
import logging
import re
import time
import zlib
from collections import defaultdict
from datetime import datetime

import discord
from discord.ext import commands, tasks

log = logging.getLogger("bot")

SQL = """
CREATE TABLE IF NOT EXISTS bk_backups (
    id INTEGER PRIMARY KEY AUTOINCREMENT, guild_id INTEGER NOT NULL, name TEXT NOT NULL, ts REAL NOT NULL,
    kind TEXT NOT NULL DEFAULT 'manual', by_id INTEGER, by_name TEXT, locked INTEGER DEFAULT 0,
    data BLOB NOT NULL, roles INTEGER, channels INTEGER, members INTEGER, bans INTEGER, size INTEGER);
CREATE INDEX IF NOT EXISTS bk_b_g ON bk_backups (guild_id, id DESC);
CREATE TABLE IF NOT EXISTS bk_ops (
    id INTEGER PRIMARY KEY AUTOINCREMENT, guild_id INTEGER NOT NULL, ts REAL NOT NULL, kind TEXT NOT NULL,
    backup_id INTEGER, backup_name TEXT, actor_id INTEGER, actor_name TEXT, status TEXT NOT NULL,
    detail TEXT, done_ts REAL);
CREATE INDEX IF NOT EXISTS bk_o_g ON bk_ops (guild_id, id DESC);
CREATE TABLE IF NOT EXISTS bk_settings (guild_id INTEGER PRIMARY KEY, data TEXT NOT NULL);
"""

KINDS = {"category", "text", "news", "voice", "stage_voice", "forum"}
RS = "استعادة نسخة احتياطية"
PERM_AR = {
    0: "إنشاء دعوات", 1: "طرد الأعضاء", 2: "حظر الأعضاء", 3: "مدير (Administrator)", 4: "إدارة الرومات",
    5: "إدارة السيرفر", 6: "إضافة تفاعلات", 7: "سجل التدقيق", 8: "أولوية التحدث", 9: "بث", 10: "رؤية الروم",
    11: "إرسال رسائل", 12: "رسائل TTS", 13: "إدارة الرسائل", 14: "تضمين الروابط", 15: "إرفاق ملفات",
    16: "قراءة السجل", 17: "منشن الكل", 18: "إيموجي خارجي", 19: "إحصائيات السيرفر", 20: "اتصال صوتي",
    21: "تحدث", 22: "كتم صوتي", 23: "تصميم سماعة", 24: "نقل الأعضاء", 25: "كشف الصوت", 26: "تغيير الاسم",
    27: "إدارة الأسماء", 28: "إدارة الرتب", 29: "إدارة الويب هوك", 30: "إدارة الإيموجي", 31: "أوامر التطبيقات",
    32: "طلب التحدث", 33: "إدارة الفعاليات", 34: "إدارة الثريدات", 35: "ثريد عام", 36: "ثريد خاص",
    37: "ستيكر خارجي", 38: "إرسال في الثريدات", 39: "أنشطة مدمجة", 40: "كتم الأعضاء (Timeout)",
    42: "لوحة الأصوات", 43: "إنشاء إيموجي", 44: "إنشاء فعاليات", 45: "أصوات خارجية", 46: "رسائل صوتية",
    49: "استطلاعات", 50: "تطبيقات خارجية"}
VERIF = {0: "بدون", 1: "منخفض", 2: "متوسط", 3: "عالي", 4: "الأعلى"}
NOTIF = {0: "كل الرسائل", 1: "المنشن فقط"}
FILT = {0: "معطّل", 1: "الأعضاء بدون رتب", 2: "الكل"}
SDEF = {"admins_restore": False, "admins_delete": True, "max_keep": 10, "auto_on": False,
        "auto_hours": 24, "inc_members": True, "inc_bans": True}
REMAP_KEYS = {"category_id", "log_channel_id", "channel", "support_roles", "roles", "channels",
              "trusted_roles", "allow_roles", "talk_roles", "keep_open"}


def _i(v, d=0) -> int:
    try:
        return int(v)
    except (TypeError, ValueError):
        return d


def perm_names(v: int) -> list:
    return [PERM_AR.get(i, f"#{i}") for i in range(64) if (v >> i) & 1]


def norm_settings(raw) -> dict:
    raw = raw if isinstance(raw, dict) else {}
    out = {k: bool(raw.get(k, SDEF[k])) for k in ("admins_restore", "admins_delete", "auto_on", "inc_members", "inc_bans")}
    out["max_keep"] = max(3, min(50, _i(raw.get("max_keep"), 10)))
    h = _i(raw.get("auto_hours"), 24)
    out["auto_hours"] = h if h in (6, 12, 24, 72, 168) else 24
    return out


def pack(snap: dict):
    raw = json.dumps(snap, ensure_ascii=False, separators=(",", ":")).encode()
    return zlib.compress(raw, 6), len(raw)


def unpack(blob) -> dict:
    return json.loads(zlib.decompress(bytes(blob)).decode())


def now_name() -> str:
    return "نسخة " + datetime.now().strftime("%Y-%m-%d %H:%M")


# ====================== أخذ لقطة من السيرفر ======================
def cid(x):
    return x.id if x is not None else None


async def make_snapshot(g, members=True, bans=True) -> dict:
    roles = [{"id": r.id, "name": r.name, "color": r.colour.value, "hoist": r.hoist,
              "mentionable": r.mentionable, "permissions": r.permissions.value, "position": r.position}
             for r in g.roles if not r.is_default() and not r.managed]
    chans = []
    for ch in g.channels:
        t = ch.type.name
        if t not in KINDS:
            continue
        d = {"id": ch.id, "type": t, "name": ch.name, "position": ch.position,
             "parent": getattr(ch, "category_id", None), "ow": []}
        for tgt, ow in ch.overwrites.items():
            al, de = ow.pair()
            d["ow"].append({"id": tgt.id, "role": isinstance(tgt, discord.Role), "allow": al.value, "deny": de.value})
        if t in ("text", "news", "forum"):
            d.update(topic=getattr(ch, "topic", None), nsfw=bool(getattr(ch, "nsfw", False)),
                     slow=getattr(ch, "slowmode_delay", 0) or 0)
        if t in ("voice", "stage_voice"):
            d.update(bitrate=getattr(ch, "bitrate", 64000), limit=getattr(ch, "user_limit", 0) or 0)
        chans.append(d)
    loc = getattr(g.preferred_locale, "value", None)
    guild = {"name": g.name, "verification": g.verification_level.value, "notifications": g.default_notifications.value,
             "content_filter": g.explicit_content_filter.value, "afk_channel": cid(g.afk_channel),
             "afk_timeout": g.afk_timeout, "system_channel": cid(g.system_channel),
             "system_flags": g.system_channel_flags.value, "rules_channel": cid(g.rules_channel),
             "updates_channel": cid(g.public_updates_channel), "locale": loc,
             "community": "COMMUNITY" in g.features}
    mem = {}
    if members:
        for m in g.members:
            ids = [r.id for r in m.roles if not r.is_default() and not r.managed]
            if ids:
                mem[str(m.id)] = ids
    bl = []
    if bans:
        try:
            async for b in g.bans(limit=5000):
                bl.append({"id": b.user.id, "reason": (b.reason or "")[:200]})
        except discord.HTTPException:
            pass
    return {"v": 1, "gid": g.id, "guild": guild, "everyone": {"permissions": g.default_role.permissions.value},
            "roles": roles, "channels": chans, "members": mem, "bans": bl}


# ====================== المقارنة (منطق صرف) ======================
def pair(A, B, key):
    bi = {x["id"]: x for x in B}
    pairs, used, left = [], set(), []
    for a in A:
        b = bi.get(a["id"])
        if b is not None:
            pairs.append((a, b))
            used.add(b["id"])
        else:
            left.append(a)
    kb = defaultdict(list)
    for b in B:
        if b["id"] not in used:
            kb[key(b)].append(b)
    removed = []
    for a in left:
        lst = kb.get(key(a))
        if lst:
            pairs.append((a, lst.pop(0)))
        else:
            removed.append(a)
    return pairs, [b for lst in kb.values() for b in lst], removed


def role_changes(a, b) -> list:
    out = []
    if a["name"] != b["name"]:
        out.append(f"الاسم: {a['name']} ← {b['name']}")
    if a["color"] != b["color"]:
        out.append(f"اللون: #{a['color']:06x} ← #{b['color']:06x}")
    for f, lab in (("hoist", "عرض منفصل"), ("mentionable", "قابلة للمنشن")):
        if a[f] != b[f]:
            out.append(f"{lab}: {'نعم' if a[f] else 'لا'} ← {'نعم' if b[f] else 'لا'}")
    pa, pb = a["permissions"], b["permissions"]
    if pa != pb:
        add, rem = perm_names(pb & ~pa), perm_names(pa & ~pb)
        if add:
            out.append("صلاحيات أُضيفت: " + "، ".join(add))
        if rem:
            out.append("صلاحيات أُزيلت: " + "، ".join(rem))
    return out


def ow_map(snap, ch) -> dict:
    names = {r["id"]: r["name"] for r in snap["roles"]}
    out = {}
    for o in ch["ow"]:
        if o["role"]:
            k = "@everyone" if o["id"] == snap["gid"] else "رتبة:" + names.get(o["id"], str(o["id"]))
        else:
            k = f"عضو:{o['id']}"
        out[k] = (o["allow"], o["deny"])
    return out


def chan_changes(sa, sb, a, b) -> list:
    out = []
    na = {c["id"]: c["name"] for c in sa["channels"]}
    nb = {c["id"]: c["name"] for c in sb["channels"]}
    for f, lab in (("name", "الاسم"), ("type", "النوع"), ("topic", "الوصف"), ("nsfw", "حساس"), ("slow", "البطيء"),
                   ("bitrate", "البت ريت"), ("limit", "حد الأعضاء")):
        if a.get(f) != b.get(f):
            out.append(f"{lab}: {a.get(f) or '—'} ← {b.get(f) or '—'}")
    pa, pb = na.get(a["parent"], "—"), nb.get(b["parent"], "—")
    if pa != pb:
        out.append(f"الكاتيقوري: {pa} ← {pb}")
    oa, ob = ow_map(sa, a), ow_map(sb, b)
    add, rem = [k for k in ob if k not in oa], [k for k in oa if k not in ob]
    chg = [k for k in oa if k in ob and oa[k] != ob[k]]
    if add or rem or chg:
        out.append(f"صلاحيات مخصصة: +{len(add)} −{len(rem)} ~{len(chg)}")
    return out


def show_gs(snap, key, v):
    if v is None:
        return "—"
    if key in ("afk_channel", "system_channel", "rules_channel", "updates_channel"):
        return next((c["name"] for c in snap["channels"] if c["id"] == v), "—")
    return {"verification": VERIF, "notifications": NOTIF, "content_filter": FILT}.get(key, {}).get(v, str(v))


GS = [("name", "اسم السيرفر"), ("verification", "مستوى التحقق"), ("notifications", "الإشعارات الافتراضية"),
      ("content_filter", "فلتر المحتوى"), ("afk_timeout", "مهلة AFK (ثانية)"), ("afk_channel", "روم AFK"),
      ("system_channel", "روم النظام"), ("rules_channel", "روم القوانين"), ("updates_channel", "روم التحديثات"),
      ("locale", "اللغة")]


def compare(sa: dict, sb: dict) -> dict:
    settings = []
    for k, lab in GS:
        va, vb = show_gs(sa, k, sa["guild"].get(k)), show_gs(sb, k, sb["guild"].get(k))
        if va != vb:
            settings.append({"label": lab, "a": str(va), "b": str(vb)})
    ea, eb = sa["everyone"]["permissions"], sb["everyone"]["permissions"]
    if ea != eb:
        add, rem = perm_names(eb & ~ea), perm_names(ea & ~eb)
        settings.append({"label": "صلاحيات @everyone",
                         "a": ("أُزيلت: " + "، ".join(rem)) if rem else "—",
                         "b": ("أُضيفت: " + "، ".join(add)) if add else "—"})
    rp, radd, rrem = pair(sa["roles"], sb["roles"], lambda r: r["name"])
    roles = {"added": [r["name"] for r in radd], "removed": [r["name"] for r in rrem],
             "changed": [{"name": b["name"], "changes": ch} for a, b in rp if (ch := role_changes(a, b))]}
    cp, cadd, crem = pair(sa["channels"], sb["channels"], lambda c: (c["type"], c["name"]))
    label = lambda c: f"{'📁' if c['type'] == 'category' else '#'} {c['name']}"
    chans = {"added": [label(c) for c in cadd], "removed": [label(c) for c in crem],
             "changed": [{"name": label(b), "changes": ch} for a, b in cp if (ch := chan_changes(sa, sb, a, b))]}
    return {"settings": settings, "roles": roles, "channels": chans,
            "members": [len(sa["members"]), len(sb["members"])], "bans": [len(sa["bans"]), len(sb["bans"])]}


def remap_json(o, idmap, key=None):
    """يحوّل آيديات الرومات والرتب القديمة للجديدة داخل إعدادات الأقسام الثانية"""
    if isinstance(o, dict):
        return {k: remap_json(v, idmap, k) for k, v in o.items()}
    if isinstance(o, list):
        return [remap_json(v, idmap, key) for v in o]
    if key in REMAP_KEYS and isinstance(o, int) and o in idmap:
        return idmap[o]
    return o


# ====================== الكوج ======================
class Backups(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.running = set()
        self.prog = {}
        self.bg = set()

    async def cog_load(self):
        db = self.bot.db.conn
        await db.executescript(SQL)
        await db.execute("UPDATE bk_ops SET status = 'fail', detail = 'انقطعت بسبب إعادة تشغيل البوت', done_ts = ? "
                         "WHERE status = 'running'", (time.time(),))
        await db.commit()
        self.auto_loop.start()
        web = getattr(self.bot, "web", None)
        if web is not None:
            register_web(web, self)

    async def cog_unload(self):
        self.auto_loop.cancel()

    def spawn(self, coro):
        t = asyncio.create_task(coro)
        self.bg.add(t)
        t.add_done_callback(self.bg.discard)

    async def member_of(self, g, uid):
        m = g.get_member(uid)
        if m is None:
            try:
                m = await g.fetch_member(uid)
            except discord.HTTPException:
                return None
        return m

    # ---------- الإعدادات ----------
    async def settings(self, gid) -> dict:
        cur = await self.bot.db.conn.execute("SELECT data FROM bk_settings WHERE guild_id = ?", (gid,))
        row = await cur.fetchone()
        raw = {}
        if row:
            try:
                raw = json.loads(row["data"])
            except ValueError:
                raw = {}
        return norm_settings(raw)

    async def save_settings(self, gid, s):
        await self.bot.db.conn.execute(
            "INSERT INTO bk_settings (guild_id, data) VALUES (?, ?) ON CONFLICT(guild_id) DO UPDATE SET data = excluded.data",
            (gid, json.dumps(s)))
        await self.bot.db.conn.commit()

    # ---------- سجل العمليات ----------
    async def op(self, gid, kind, who, status, detail="", bid=None, bname=""):
        cur = await self.bot.db.conn.execute(
            "INSERT INTO bk_ops (guild_id, ts, kind, backup_id, backup_name, actor_id, actor_name, status, detail, done_ts) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (gid, time.time(), kind, bid, bname, who[0], who[1], status, detail,
             None if status == "running" else time.time()))
        await self.bot.db.conn.commit()
        return cur.lastrowid

    async def op_done(self, oid, status, detail):
        await self.bot.db.conn.execute("UPDATE bk_ops SET status = ?, detail = ?, done_ts = ? WHERE id = ?",
                                       (status, detail, time.time(), oid))
        await self.bot.db.conn.commit()

    async def ops(self, gid, kind="", before=0, limit=25):
        sql, a = "SELECT * FROM bk_ops WHERE guild_id = ?", [gid]
        if kind:
            sql += " AND kind = ?"
            a.append(kind)
        if before:
            sql += " AND id < ?"
            a.append(before)
        cur = await self.bot.db.conn.execute(sql + " ORDER BY id DESC LIMIT ?", a + [limit + 1])
        rows = [dict(r) for r in await cur.fetchall()]
        items = [{"id": r["id"], "ts": r["ts"], "kind": r["kind"], "backup": r["backup_name"] or "",
                  "bid": r["backup_id"], "by": r["actor_name"] or "", "by_id": str(r["actor_id"] or ""),
                  "status": r["status"], "detail": r["detail"] or "", "done": r["done_ts"]} for r in rows[:limit]]
        return items, len(rows) > limit

    # ---------- النسخ ----------
    @staticmethod
    def row_client(r) -> dict:
        return {"id": r["id"], "name": r["name"], "ts": r["ts"], "kind": r["kind"], "by": r["by_name"] or "",
                "by_id": str(r["by_id"] or ""), "locked": bool(r["locked"]), "roles": r["roles"], "channels": r["channels"],
                "members": r["members"], "bans": r["bans"], "size": r["size"]}

    async def list_rows(self, gid):
        cur = await self.bot.db.conn.execute(
            "SELECT id, name, ts, kind, by_id, by_name, locked, roles, channels, members, bans, size "
            "FROM bk_backups WHERE guild_id = ? ORDER BY id DESC", (gid,))
        return [dict(r) for r in await cur.fetchall()]

    async def get_row(self, gid, bid):
        cur = await self.bot.db.conn.execute("SELECT * FROM bk_backups WHERE id = ? AND guild_id = ?", (bid, gid))
        r = await cur.fetchone()
        return dict(r) if r else None

    async def snap_of(self, g, ref):
        """ref: آيدي نسخة أو 'current'"""
        if ref == "current":
            s = await make_snapshot(g, members=False, bans=False)
            return s, {"id": 0, "name": "الوضع الحالي للسيرفر", "ts": time.time()}
        r = await self.get_row(g.id, _i(ref))
        if not r:
            return None, None
        return unpack(r["data"]), {"id": r["id"], "name": r["name"], "ts": r["ts"]}

    async def create(self, g, name, who, kind="manual", members=True, bans=True) -> dict:
        snap = await make_snapshot(g, members, bans)
        blob, size = pack(snap)
        name = (name or "").strip()[:60] or now_name()
        cur = await self.bot.db.conn.execute(
            "INSERT INTO bk_backups (guild_id, name, ts, kind, by_id, by_name, data, roles, channels, members, bans, size) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (g.id, name, time.time(), kind, who[0], who[1], blob, len(snap["roles"]), len(snap["channels"]),
             len(snap["members"]), len(snap["bans"]), size))
        await self.bot.db.conn.commit()
        bid = cur.lastrowid
        await self.prune(g.id)
        return {"id": bid, "name": name, "roles": len(snap["roles"]), "channels": len(snap["channels"]),
                "members": len(snap["members"]), "bans": len(snap["bans"])}

    async def prune(self, gid):
        keep = (await self.settings(gid))["max_keep"]
        cur = await self.bot.db.conn.execute(
            "SELECT id FROM bk_backups WHERE guild_id = ? AND locked = 0 ORDER BY id DESC", (gid,))
        ids = [r["id"] for r in await cur.fetchall()]
        for bid in ids[keep:]:
            await self.bot.db.conn.execute("DELETE FROM bk_backups WHERE id = ?", (bid,))
        await self.bot.db.conn.commit()

    # ---------- النسخ التلقائي ----------
    @tasks.loop(minutes=20)
    async def auto_loop(self):
        try:
            for g in self.bot.guilds:
                s = await self.settings(g.id)
                if not s["auto_on"] or g.id in self.running:
                    continue
                cur = await self.bot.db.conn.execute(
                    "SELECT MAX(ts) FROM bk_backups WHERE guild_id = ? AND kind = 'auto'", (g.id,))
                last = (await cur.fetchone())[0] or 0
                if time.time() - last < s["auto_hours"] * 3600:
                    continue
                who = (0, "النسخ التلقائي")
                try:
                    r = await self.create(g, "تلقائية • " + datetime.now().strftime("%Y-%m-%d %H:%M"), who, "auto",
                                          s["inc_members"], s["inc_bans"])
                    await self.op(g.id, "auto", who, "ok", f"{r['roles']} رتبة • {r['channels']} روم", r["id"], r["name"])
                except Exception as ex:
                    await self.op(g.id, "auto", who, "fail", str(ex)[:200])
        except Exception:
            log.exception("خطأ في النسخ التلقائي")

    @auto_loop.before_loop
    async def _wait(self):
        await self.bot.wait_until_ready()

    # ====================== الاستعادة ======================
    async def start_restore(self, g, bid, opts, who) -> str | None:
        if g.id in self.running:
            return "فيه استعادة شغالة الحين، انتظر لين تخلص."
        r = await self.get_row(g.id, bid)
        if not r:
            return "النسخة مو موجودة."
        p = g.me.guild_permissions
        if not p.administrator:
            miss = [n for n, ok in (("إدارة الرتب", p.manage_roles), ("إدارة الرومات", p.manage_channels),
                                    ("إدارة السيرفر", p.manage_guild)) if not ok]
            if miss:
                return "البوت ينقصه: " + "، ".join(miss) + " (الأفضل Administrator)."
        self.running.add(g.id)
        try:
            safety = await self.create(g, "نسخة أمان قبل استعادة «" + r["name"][:30] + "»", who, "safety")
            await self.op(g.id, "create", who, "ok", f"نسخة أمان تلقائية قبل الاستعادة ({safety['roles']} رتبة • {safety['channels']} روم)",
                          safety["id"], "نسخة أمان")
            oid = await self.op(g.id, "restore", who, "running", "بدأت الاستعادة", bid, r["name"])
        except Exception as ex:
            self.running.discard(g.id)
            log.exception("فشل التحضير للاستعادة")
            return f"فشل تجهيز نسخة الأمان: {str(ex)[:100]}"
        self.prog[g.id] = {"op": oid, "text": "جاري التجهيز...", "done": False, "status": "running"}
        self.spawn(self.do_restore(g, unpack(r["data"]), opts, oid, safety["id"]))
        return None

    def say(self, gid, text):
        if gid in self.prog:
            self.prog[gid]["text"] = text

    async def do_restore(self, g, snap, opts, oid, safety_id):
        st = defaultdict(int)
        notes = []
        idmap = {}
        status = "ok"
        try:
            me = g.me
            bot_top = me.top_role
            admin = me.guild_permissions.administrator
            botperm = me.guild_permissions.value
            everyone = g.default_role
            old_roles = [r for r in g.roles if not r.is_default() and not r.managed]
            old_chans = list(g.channels)
            for r in g.roles:
                if r.managed:
                    idmap[r.id] = r.id
            new_roles, new_chans = {}, {}
            roles_first = len(old_roles) + len(snap["roles"]) > 240
            chans_first = len(old_chans) + len(snap["channels"]) > 480

            async def delete_roles():
                keep = {r.id for r in new_roles.values()}
                todo = [r for r in old_roles if r.id not in keep]
                for i, r in enumerate(todo, 1):
                    self.say(g.id, f"حذف الرتب القديمة ({i}/{len(todo)})")
                    if r >= bot_top:
                        st["roles_skip"] += 1
                        continue
                    try:
                        await r.delete(reason=RS)
                        st["roles_del"] += 1
                    except discord.HTTPException:
                        st["roles_fail"] += 1
                    await asyncio.sleep(0.3)

            async def delete_chans():
                keep = {c.id for c in new_chans.values()}
                todo = [c for c in old_chans if c.id not in keep]
                todo.sort(key=lambda c: c.type.name == "category")
                for i, c in enumerate(todo, 1):
                    self.say(g.id, f"حذف الرومات القديمة ({i}/{len(todo)})")
                    try:
                        await c.delete(reason=RS)
                        st["ch_del"] += 1
                    except discord.HTTPException:
                        st["ch_fail"] += 1
                    await asyncio.sleep(0.3)

            if roles_first:
                await delete_roles()
            if chans_first:
                await delete_chans()

            # 1) الرتب (من الأعلى للأدنى عشان يطلع الترتيب صحيح)
            rl = sorted(snap["roles"], key=lambda r: -r["position"])
            for i, r in enumerate(rl, 1):
                self.say(g.id, f"إنشاء الرتب ({i}/{len(rl)})")
                perms = r["permissions"] if admin else r["permissions"] & botperm
                try:
                    nr = await g.create_role(name=r["name"], permissions=discord.Permissions(perms),
                                             colour=discord.Colour(r["color"]), hoist=r["hoist"],
                                             mentionable=r["mentionable"], reason=RS)
                    new_roles[r["id"]] = nr
                    idmap[r["id"]] = nr.id
                    st["roles_new"] += 1
                except discord.HTTPException:
                    st["roles_fail"] += 1
                await asyncio.sleep(0.4)

            # 2) الرومات
            def overwrites(spec):
                out = {}
                for o in spec["ow"]:
                    if o["role"]:
                        tgt = everyone if o["id"] == snap["gid"] else new_roles.get(o["id"]) or g.get_role(idmap.get(o["id"], 0))
                    else:
                        tgt = g.get_member(o["id"])
                    if tgt is None:
                        continue
                    allow = o["allow"] if admin else o["allow"] & botperm
                    out[tgt] = discord.PermissionOverwrite.from_pair(discord.Permissions(allow), discord.Permissions(o["deny"]))
                return out

            async def make_channel(spec, cat):
                t, ow, name = spec["type"], overwrites(spec), spec["name"]
                if t == "category":
                    return await g.create_category(name, overwrites=ow, reason=RS)
                if t in ("text", "news"):
                    kw = dict(category=cat, overwrites=ow, topic=spec.get("topic") or None, nsfw=spec.get("nsfw", False),
                              slowmode_delay=spec.get("slow", 0), reason=RS)
                    if t == "news":
                        try:
                            return await g.create_text_channel(name, news=True, **kw)
                        except discord.HTTPException:
                            pass
                    return await g.create_text_channel(name, **kw)
                if t == "voice":
                    return await g.create_voice_channel(name, category=cat, overwrites=ow, user_limit=spec.get("limit", 0),
                                                        bitrate=min(spec.get("bitrate", 64000), g.bitrate_limit), reason=RS)
                if t == "stage_voice":
                    return await g.create_stage_channel(name, category=cat, overwrites=ow, reason=RS)
                return await g.create_forum(name, category=cat, overwrites=ow, topic=spec.get("topic") or None,
                                            nsfw=spec.get("nsfw", False), slowmode_delay=spec.get("slow", 0), reason=RS)

            cats = sorted([c for c in snap["channels"] if c["type"] == "category"], key=lambda c: c["position"])
            rest = [c for c in snap["channels"] if c["type"] != "category"]
            order = [(c, None) for c in sorted((c for c in rest if not c["parent"]), key=lambda c: c["position"])]
            for cat in cats:
                order.append((cat, None))
                order += [(c, cat["id"]) for c in sorted((c for c in rest if c["parent"] == cat["id"]), key=lambda c: c["position"])]
            order += [(c, c["parent"]) for c in rest if c["parent"] and c["parent"] not in {x["id"] for x in cats}]
            for i, (spec, pid) in enumerate(order, 1):
                self.say(g.id, f"إنشاء الرومات ({i}/{len(order)})")
                try:
                    nc = await make_channel(spec, new_chans.get(pid) if pid else None)
                    new_chans[spec["id"]] = nc
                    idmap[spec["id"]] = nc.id
                    st["ch_new"] += 1
                except discord.HTTPException:
                    st["ch_fail"] += 1
                await asyncio.sleep(0.4)

            # 3) إعدادات السيرفر و @everyone (قبل حذف القديم عشان روم القوانين والتحديثات)
            self.say(g.id, "ضبط إعدادات السيرفر")
            try:
                await everyone.edit(permissions=discord.Permissions(snap["everyone"]["permissions"] if admin
                                                                    else snap["everyone"]["permissions"] & botperm), reason=RS)
            except discord.HTTPException:
                notes.append("تعذر ضبط صلاحيات @everyone")
            if opts.get("settings"):
                gs = snap["guild"]
                kw = {"name": gs["name"], "verification_level": discord.VerificationLevel(gs["verification"]),
                      "default_notifications": discord.NotificationLevel(gs["notifications"]),
                      "explicit_content_filter": discord.ContentFilter(gs["content_filter"]), "afk_timeout": gs["afk_timeout"]}
                for key, arg in (("afk_channel", "afk_channel"), ("system_channel", "system_channel")):
                    if gs.get(key) in new_chans:
                        kw[arg] = new_chans[gs[key]]
                if "COMMUNITY" in g.features:
                    for key, arg in (("rules_channel", "rules_channel"), ("updates_channel", "public_updates_channel")):
                        if gs.get(key) in new_chans:
                            kw[arg] = new_chans[gs[key]]
                try:
                    fl = discord.SystemChannelFlags()
                    fl.value = gs["system_flags"]
                    kw["system_channel_flags"] = fl
                    if gs.get("locale"):
                        kw["preferred_locale"] = discord.Locale(gs["locale"])
                except (ValueError, TypeError, AttributeError):
                    pass
                try:
                    await g.edit(reason=RS, **kw)
                except (discord.HTTPException, TypeError, ValueError):
                    notes.append("تعذر ضبط بعض إعدادات السيرفر")

            # 4) حذف القديم
            if not chans_first:
                await delete_chans()
            if not roles_first:
                await delete_roles()
            try:
                limit = max(g.me.top_role.position - 1, 1)
                ordered = sorted(new_roles.items(), key=lambda kv: next(r["position"] for r in snap["roles"] if r["id"] == kv[0]))
                await g.edit_role_positions({r: min(i + 1, limit) for i, (_, r) in enumerate(ordered)}, reason=RS)
            except (discord.HTTPException, StopIteration, TypeError):
                notes.append("ما قدرت أرتب الرتب بالكامل (ارفع رتبة البوت)")

            # 5) رتب الأعضاء
            if opts.get("members"):
                items = list(snap["members"].items())
                for i, (uid, rids) in enumerate(items, 1):
                    m = g.get_member(int(uid))
                    if m is None:
                        continue
                    want = [new_roles[r] for r in rids if r in new_roles and new_roles[r] < bot_top]
                    want = [r for r in want if r not in m.roles]
                    if want:
                        self.say(g.id, f"إرجاع رتب الأعضاء ({i}/{len(items)})")
                        try:
                            await m.add_roles(*want, reason=RS)
                            st["members"] += 1
                        except discord.HTTPException:
                            st["members_fail"] += 1
                        await asyncio.sleep(0.35)

            # 6) الحظر (إضافة فقط، ما نفك حظر أحد)
            if opts.get("bans"):
                for b in snap["bans"]:
                    try:
                        await g.ban(discord.Object(id=b["id"]), reason=RS)
                        st["bans"] += 1
                    except discord.HTTPException:
                        pass
                    await asyncio.sleep(0.3)

            # 7) نقل إعدادات الأقسام الثانية (تكت/حماية) للآيديات الجديدة
            self.say(g.id, "تحديث إعدادات الأقسام الأخرى")
            await self.remap_settings(g.id, idmap)

            fails = st["roles_fail"] + st["ch_fail"] + st["members_fail"]
            if fails or notes or st["roles_skip"]:
                status = "partial"
        except Exception as ex:
            log.exception("فشلت الاستعادة")
            status = "fail"
            notes.append(f"خطأ: {str(ex)[:120]}")
        finally:
            self.running.discard(g.id)
        detail = (f"رتب: +{st['roles_new']} −{st['roles_del']} • رومات: +{st['ch_new']} −{st['ch_del']} • "
                  f"أعضاء: {st['members']} • حظر: {st['bans']}")
        if st["roles_fail"] or st["ch_fail"]:
            detail += f" • فشل: {st['roles_fail']} رتبة، {st['ch_fail']} روم"
        if st["roles_skip"]:
            detail += f" • تخطيت {st['roles_skip']} رتبة أعلى من البوت"
        if notes:
            detail += " • " + "، ".join(notes)
        detail += f" • نسخة الأمان #{safety_id}"
        await self.op_done(oid, status, detail)
        self.prog[g.id] = {"op": oid, "text": detail, "done": True, "status": status}

    async def remap_settings(self, gid, idmap):
        db = self.bot.db.conn
        try:
            cur = await db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
            tables = {r[0] for r in await cur.fetchall()}
            for table in ("ticket_settings", "prot_settings"):
                if table not in tables:
                    continue
                cur = await db.execute(f"SELECT data FROM {table} WHERE guild_id = ?", (gid,))
                row = await cur.fetchone()
                if not row:
                    continue
                new = remap_json(json.loads(row["data"]), idmap)
                await db.execute(f"UPDATE {table} SET data = ? WHERE guild_id = ?", (json.dumps(new, ensure_ascii=False), gid))
            await db.commit()
            pc = self.bot.get_cog("Protection")
            if pc is not None:
                pc.cache.pop(gid, None)
        except Exception:
            log.exception("فشل تحديث إعدادات الأقسام بعد الاستعادة")


async def setup(bot: commands.Bot):
    await bot.add_cog(Backups(bot))


# ====================== صفحات لوحة التحكم ======================
CARD_DESC = "نسخ واستعادة ومقارنة للرتب والرومات"


def add_section_card(D):
    """يضيف بطاقة «النسخ الاحتياطي» جنب باقي الأقسام بدون تعديل dashboard.py"""
    if hasattr(D, "register_section"):
        D.register_section("backups", 3, "💾", "النسخ الاحتياطي", CARD_DESC, "/g/{gid}/backups")
        return
    if getattr(D.app_page, "_bk", False):
        return
    orig = D.app_page

    def patched(sess, title, body, status=200):
        gid = sess.get("gid")
        if (gid and '<div class="secs">' in body and 'class="sh">الأقسام' in body
                and "/backups" not in body and body.rstrip().endswith("</div></div>")):
            card = (f'<div class="card sec"><div class="ic">💾</div><h3>النسخ الاحتياطي</h3><p>{CARD_DESC}</p>'
                    f'<a class="btn sm" href="/g/{gid}/backups">تعديل</a></div>')
            body = body.rstrip()[:-6] + card + "</div>"
        return orig(sess, title, body, status)

    patched._bk = True
    D.app_page = patched


BCSS = """
.pill{font-size:12px;padding:3px 10px;border-radius:20px;border:1px solid #c8a45d55;color:#b8a98e;display:inline-block}
.pill.on{background:#12351f;border-color:#2c6b45;color:#9be8b3}
.pill.warn{background:#3b2a0a;border-color:#a37a0d;color:#ffd98a}
.pill.bad{background:#2a0508;border-color:#a30d26;color:#ffb3b3}
.sw{display:flex;align-items:center;justify-content:space-between;gap:12px;margin:0;padding:12px 0;border-top:1px solid #c8a45d1f;color:#f3ead7;font-size:15px;cursor:pointer}
.sw input{display:none}
.sw i{width:46px;height:26px;border-radius:30px;background:#3a1a1f;position:relative;flex:none;transition:.2s}
.sw i:after{content:"";position:absolute;top:3px;right:3px;width:20px;height:20px;border-radius:50%;background:#e8cf9a;transition:.2s}
.sw input:checked + i{background:#a30d26}
.sw input:checked + i:after{right:23px}
.sw.off{opacity:.5;pointer-events:none}
.bk{padding:12px 0;border-top:1px solid #c8a45d1f}
.bk:first-child{border-top:0}
.bkh{display:flex;justify-content:space-between;gap:8px;align-items:center;font-weight:800}
.bkm{color:#b8a98e;font-size:13px;margin:4px 0;line-height:1.8}
.acts{display:flex;gap:8px;flex-wrap:wrap;margin-top:8px}
.kv2{display:flex;justify-content:space-between;gap:10px;padding:8px 0;border-top:1px solid #c8a45d1f;font-size:14px}
.kv2:first-child{border-top:0}.kv2 span{color:#b8a98e}.kv2 b{text-align:left;word-break:break-word}
.dl{margin:6px 0;padding:0;list-style:none;font-size:14px;line-height:1.9}
.dl li{border-top:1px dashed #c8a45d22;padding:4px 0;word-break:break-word}
.add{color:#9be8b3}.rem{color:#ffb3b3}.chg{color:#ffd98a}
.dot{display:inline-block;width:11px;height:11px;border-radius:50%;margin-inline-end:6px;vertical-align:middle}
.cm{border-inline-start:3px solid #c8a45d55;padding-inline-start:10px;margin:8px 0}
"""

PAGE = r"""
<div class="row"><h1>💾 النسخ الاحتياطي</h1><a class="btn alt sm" href="/g/__GID__">رجوع</a></div>
<div class="steps" id="steps"></div>
<div id="view"></div>
<div class="ov" id="ov"><div class="sheet" id="sh"></div></div>
<div class="toast" id="toast"></div>
<script>
(function(){
var S=__INIT__,B='/api/'+S.gid+'/backups/',tt,cur=1,L=[],ST=S.settings,RUN=null,poll=null;
var KIND={manual:'يدوية',auto:'تلقائية',safety:'نسخة أمان'};
var OPL={create:'➕ إنشاء',auto:'⏱️ نسخ تلقائي',restore:'♻️ استعادة',delete:'🗑️ حذف',rename:'✏️ تسمية',lock:'🔒 حماية',download:'⬇️ تنزيل',settings:'⚙️ إعدادات'};
var STL={ok:['✅ نجحت','on'],partial:['⚠️ نجحت جزئياً','warn'],fail:['❌ فشلت','bad'],running:['⏳ جارية','warn']};
var NAMES=['إنشاء نسخة','النسخ','استعادة','مقارنة النسخ','إدارة النسخ','سجل العمليات','الإعدادات'];
function $(i){return document.getElementById(i)}
function el(t,c,x){var n=document.createElement(t);if(c)n.className=c;if(x!==undefined)n.textContent=x;return n}
function toast(t){var b=$('toast');b.textContent=t;b.classList.add('on');clearTimeout(tt);tt=setTimeout(function(){b.classList.remove('on')},3200)}
function api(m,u,b){var o={method:m,credentials:'same-origin',headers:{'X-CSRF':S.csrf}};
 if(b!==undefined){o.headers['Content-Type']='application/json';o.body=JSON.stringify(b)}
 return fetch(u,o).then(function(r){return r.json()}).catch(function(){return {ok:false,error:'تعذر الاتصال بالسيرفر.'}})}
function dt(ts){return new Date(ts*1000).toLocaleString('ar')}
function pill(t,k){return el('span','pill '+(k||''),t)}
function sw(label,get,set,off){var l=el('label','sw'+(off?' off':'')),i=document.createElement('input');i.type='checkbox';i.checked=!!get;
 i.onchange=function(){set(this.checked)};l.appendChild(el('span','',label));l.appendChild(i);l.appendChild(document.createElement('i'));return l}
function sel(opts,val,fn){var s=document.createElement('select');opts.forEach(function(o){var p=document.createElement('option');p.value=o[0];p.textContent=o[1];s.appendChild(p)});s.value=String(val);s.onchange=function(){fn(this.value)};return s}
function btn(t,c,fn){var b=el('button','btn '+(c||'alt')+' sm',t);b.type='button';b.onclick=fn;return b}
function sheet(build){var s=$('sh');s.textContent='';build(s);var x=btn('إغلاق','alt',function(){$('ov').classList.remove('open')});x.className='btn alt wide';x.style.marginTop='12px';s.appendChild(x);$('ov').classList.add('open')}
function load(){return api('GET',B+'list').then(function(r){if(r.ok){L=r.items;ST=r.settings;RUN=r.running}return r})}
function tabs(){var s=$('steps');s.textContent='';NAMES.forEach(function(n,i){var b=el('button','stb'+(cur===i+1?' on':''),(i+1)+'. '+n);b.type='button';b.onclick=function(){go(i+1)};s.appendChild(b)})}
function go(n,arg){cur=n;tabs();clearInterval(poll);var v=$('view');v.textContent='';window.scrollTo(0,0);
 load().then(function(){[null,vCreate,vList,vRestore,vCompare,vManage,vLogs,vSettings][n](v,arg)})}
function empty(v){v.appendChild(el('div','card empty','ما فيه نسخ للحين. أنشئ أول نسخة من القسم 1.'))}
function who(b){return (b.by||'—')}

/* ---------- 1 إنشاء ---------- */
function vCreate(v){
 var o={members:ST.inc_members,bans:ST.inc_bans},c=el('div','card');
 c.appendChild(el('h3','','1️⃣ إنشاء نسخة جديدة'));
 c.appendChild(el('p','muted','تنحفظ: الرتب بصلاحياتها، الرومات والكاتيقوري وصلاحياتها، إعدادات السيرفر. الرسائل والصور والإيموجي ما تنحفظ.'));
 var n=document.createElement('input');n.placeholder='اسم النسخة (اختياري)';n.maxLength=60;c.appendChild(n);
 c.appendChild(sw('حفظ رتب الأعضاء (من عنده أي رتبة)',o.members,function(x){o.members=x}));
 c.appendChild(sw('حفظ قائمة المحظورين',o.bans,function(x){o.bans=x}));
 var out=el('div','');out.style.marginTop='12px';
 var b=el('button','btn wide','💾 إنشاء النسخة الآن');b.type='button';b.style.marginTop='12px';
 b.onclick=function(){b.disabled=true;b.textContent='⏳ جاري الحفظ...';
  api('POST',B+'create',{name:n.value,members:o.members,bans:o.bans}).then(function(r){b.disabled=false;b.textContent='💾 إنشاء النسخة الآن';out.textContent='';
   if(!r.ok){out.appendChild(el('div','card err',r.error||'صار خطأ'));return}
   var k=r.item;out.appendChild(el('div','card ok','✅ تم إنشاء «'+k.name+'» — '+k.roles+' رتبة • '+k.channels+' روم • '+k.members+' عضو برتب • '+k.bans+' محظور'));n.value=''})};
 c.appendChild(b);c.appendChild(out);v.appendChild(c)}

/* ---------- معلومات النسخة ---------- */
function info(id){
 api('GET',B+'info/'+id).then(function(r){if(!r.ok){toast(r.error||'صار خطأ');return}
  sheet(function(s){var x=r.info;s.appendChild(el('h3','','ℹ️ '+x.name));
   function kv(k,val){var d=el('div','kv2');d.appendChild(el('span','',k));d.appendChild(el('b','',String(val)));s.appendChild(d)}
   kv('أُنشئت',dt(x.ts));kv('بواسطة',x.by||'—');kv('النوع',KIND[x.kind]||x.kind);kv('الحجم',Math.round(x.size/1024)+' KB');
   kv('أعضاء برتب',x.members);kv('المحظورون',x.bans);
   s.appendChild(el('h3','','⚙️ الإعدادات'));x.settings.forEach(function(p){kv(p[0],p[1])});
   s.appendChild(el('h3','','🎭 الرتب ('+x.roles.length+')'));var u=el('ul','dl');
   x.roles.forEach(function(q){var li=document.createElement('li');var d=el('span','dot');d.style.background=q.color;li.appendChild(d);
    li.appendChild(document.createTextNode(q.name+' — '+q.perms+' صلاحية'+(q.admin?' (مدير)':'')+(q.hoist?' • منفصلة':'')));u.appendChild(li)});s.appendChild(u);
   s.appendChild(el('h3','','📁 الرومات ('+x.channels_count+')'));
   x.tree.forEach(function(c){var d=el('div','cm');d.appendChild(el('b','',c.name));c.children.forEach(function(k){d.appendChild(el('div','muted',k))});s.appendChild(d)})})})}

/* ---------- 2 النسخ ---------- */
function vList(v){
 var c=el('div','card');c.appendChild(el('h3','','2️⃣ النسخ المحفوظة ('+L.length+')'));
 if(!L.length){v.appendChild(c);return empty(v)}
 L.forEach(function(b){var d=el('div','bk'),h=el('div','bkh');h.appendChild(el('span','',(b.locked?'🔒 ':'')+b.name));h.appendChild(pill(KIND[b.kind]||b.kind,b.kind==='safety'?'warn':''));d.appendChild(h);
  d.appendChild(el('div','bkm','📅 '+dt(b.ts)+'\n👤 '+who(b)+'\n🎭 '+b.roles+' رتبة • 📁 '+b.channels+' روم • 👥 '+b.members+' عضو برتب • 🔨 '+b.bans+' محظور'));d.lastChild.style.whiteSpace='pre-wrap';
  var a=el('div','acts');a.appendChild(btn('ℹ️ معلومات النسخة','alt',function(){info(b.id)}));
  a.appendChild(btn('♻️ استعادة','alt',function(){go(3,b.id)}));d.appendChild(a);c.appendChild(d)});
 v.appendChild(c)}

/* ---------- 3 استعادة ---------- */
function vRestore(v,pre){
 var c=el('div','card');c.appendChild(el('h3','','3️⃣ استعادة نسخة'));
 var w=el('div','card err');w.appendChild(el('b','','⚠️ تنبيه خطير'));
 w.appendChild(el('div','muted','الاستعادة تنشئ الرتب والرومات من النسخة ثم تحذف كل الرومات والرتب الحالية. الرسائل داخل الرومات تضيع. قبل البدء ينحفظ تلقائياً نسخة أمان من وضعك الحالي تقدر ترجع لها.'));
 c.appendChild(w);
 if(!S.can_restore){c.appendChild(el('div','card empty','🔒 الاستعادة لمالك السيرفر فقط. المالك يقدر يسمح للأدمن من قسم الإعدادات.'));v.appendChild(c);return}
 if(!L.length){v.appendChild(c);return empty(v)}
 var o={settings:true,members:true,bans:false},id=pre||L[0].id;
 c.appendChild(el('label','','النسخة'));
 c.appendChild(sel(L.map(function(b){return [b.id,b.name+' — '+dt(b.ts)]}),id,function(x){id=+x}));
 c.appendChild(sw('استعادة إعدادات السيرفر (الاسم، التحقق...)',o.settings,function(x){o.settings=x}));
 c.appendChild(sw('إرجاع رتب الأعضاء',o.members,function(x){o.members=x}));
 c.appendChild(sw('إعادة حظر المحظورين (يضيف بس، ما يفك حظر أحد)',o.bans,function(x){o.bans=x}));
 c.appendChild(el('label','','للتأكيد اكتب اسم السيرفر بالضبط: '+S.server_name));
 var t=document.createElement('input');t.placeholder='اسم السيرفر';c.appendChild(t);
 var box=el('div','');box.style.marginTop='12px';
 var b=el('button','btn wide','♻️ استعادة الآن');b.type='button';b.style.marginTop='12px';
 b.onclick=function(){
  if(t.value.trim().toLowerCase()!==S.server_name.trim().toLowerCase()){toast('اكتب اسم السيرفر بالضبط');return}
  sheet(function(s){s.appendChild(el('h3','','آخر تأكيد'));s.appendChild(el('p','muted','بيتم حذف كل رومات ورتب السيرفر الحالية واستبدالها بالنسخة. هذا الإجراء ما ينلغي، بس نسخة الأمان تنحفظ قبله.'));
   var go2=el('button','btn wide','نعم، ابدأ الاستعادة');go2.type='button';
   go2.onclick=function(){go2.disabled=true;api('POST',B+'restore',{id:id,confirm:t.value,settings:o.settings,members:o.members,bans:o.bans}).then(function(r){
    $('ov').classList.remove('open');if(!r.ok){toast(r.error||'صار خطأ');return}toast('بدأت الاستعادة');watch(box)})};s.appendChild(go2)})};
 c.appendChild(b);c.appendChild(box);v.appendChild(c);
 if(RUN&&!RUN.done)watch(box)}
function watch(box){
 clearInterval(poll);
 function tick(){api('GET',B+'status').then(function(r){if(!r.ok||!r.s)return;var s=r.s;box.textContent='';
  var c=el('div','card '+(s.done?(s.status==='fail'?'err':'ok'):''));
  c.appendChild(el('b','',s.done?(s.status==='ok'?'✅ انتهت الاستعادة':s.status==='partial'?'⚠️ انتهت جزئياً':'❌ فشلت الاستعادة'):'⏳ الاستعادة شغالة... لا تسكّر الصفحة براحتك'));
  c.appendChild(el('div','muted',s.text));box.appendChild(c);if(s.done)clearInterval(poll)})}
 tick();poll=setInterval(tick,3000)}

/* ---------- 4 مقارنة ---------- */
function list(c,title,arr,cls){if(!arr.length)return;c.appendChild(el('b','',title+' ('+arr.length+')'));var u=el('ul','dl '+cls);arr.forEach(function(x){u.appendChild(el('li','',x))});c.appendChild(u)}
function vCompare(v){
 var c=el('div','card');c.appendChild(el('h3','','4️⃣ مقارنة النسخ'));
 if(!L.length){v.appendChild(c);return empty(v)}
 var ops=L.map(function(b){return [b.id,b.name+' — '+dt(b.ts)]}),a=L[Math.min(1,L.length-1)].id,b=L[0].id;
 c.appendChild(el('label','','النسخة الأولى (الأقدم)'));c.appendChild(sel(ops,a,function(x){a=x}));
 c.appendChild(el('label','','النسخة الثانية'));c.appendChild(sel([['current','الوضع الحالي للسيرفر']].concat(ops),b,function(x){b=x}));
 var out=el('div','');out.style.marginTop='12px';
 var go1=el('button','btn wide','🔍 قارن');go1.type='button';go1.style.marginTop='12px';
 go1.onclick=function(){go1.disabled=true;out.textContent='';api('GET',B+'compare?a='+a+'&b='+b).then(function(r){go1.disabled=false;
  if(!r.ok){out.appendChild(el('div','card err',r.error||'صار خطأ'));return}
  var h=el('div','card');h.appendChild(el('b','','📅 مقارنة التاريخ'));
  var d=r.delta,days=Math.floor(Math.abs(d)/86400),hrs=Math.floor(Math.abs(d)%86400/3600);
  h.appendChild(el('div','bkm',r.a.name+' — '+dt(r.a.ts)+'\n'+r.b.name+' — '+dt(r.b.ts)+'\nالفرق: '+days+' يوم و '+hrs+' ساعة'));h.lastChild.style.whiteSpace='pre-wrap';out.appendChild(h);
  var s=el('div','card');s.appendChild(el('b','','📊 الملخص'));
  var z=r.diff;
  s.appendChild(el('div','bkm','🎭 الرتب: +'+z.roles.added.length+' −'+z.roles.removed.length+' ~'+z.roles.changed.length+'\n📁 الرومات: +'+z.channels.added.length+' −'+z.channels.removed.length+' ~'+z.channels.changed.length+'\n⚙️ إعدادات تغيّرت: '+z.settings.length+'\n👥 أعضاء برتب: '+z.members[0]+' ← '+z.members[1]));s.lastChild.style.whiteSpace='pre-wrap';out.appendChild(s);
  if(z.settings.length){var q=el('div','card');q.appendChild(el('b','','⚙️ الإعدادات المتغيرة'));z.settings.forEach(function(p){var k=el('div','kv2');k.appendChild(el('span','',p.label));k.appendChild(el('b','',p.a+' ← '+p.b));q.appendChild(k)});out.appendChild(q)}
  var rr=el('div','card');rr.appendChild(el('h3','','🎭 الرتب'));list(rr,'مضافة',z.roles.added,'add');list(rr,'محذوفة',z.roles.removed,'rem');
  list(rr,'معدّلة',z.roles.changed.map(function(x){return x.name+' — '+x.changes.join(' | ')}),'chg');
  if(!rr.querySelector('ul'))rr.appendChild(el('div','muted','ما فيه فروقات.'));out.appendChild(rr);
  var cc=el('div','card');cc.appendChild(el('h3','','📁 الرومات'));list(cc,'مضافة',z.channels.added,'add');list(cc,'محذوفة',z.channels.removed,'rem');
  list(cc,'معدّلة',z.channels.changed.map(function(x){return x.name+' — '+x.changes.join(' | ')}),'chg');
  if(!cc.querySelector('ul'))cc.appendChild(el('div','muted','ما فيه فروقات.'));out.appendChild(cc);
  var tl=el('div','card');tl.appendChild(el('h3','','🕒 تسلسل النسخ'));
  r.timeline.forEach(function(x){var k=el('div','bk');k.appendChild(el('div','bkh',x.name));k.appendChild(el('div','bkm',dt(x.ts)+' • '+x.roles+' رتبة ('+(x.dr>=0?'+':'')+x.dr+') • '+x.channels+' روم ('+(x.dc>=0?'+':'')+x.dc+')'));tl.appendChild(k)});out.appendChild(tl)})};
 c.appendChild(go1);c.appendChild(out);v.appendChild(c)}

/* ---------- 5 إدارة ---------- */
function vManage(v){
 var c=el('div','card');c.appendChild(el('h3','','5️⃣ إدارة النسخ'));
 c.appendChild(el('p','muted','سمّ النسخ، احمِ المهم من الحذف، نزّل ملف النسخة. النسخة المحمية 🔒 ما تنحذف ولا تنمسح تلقائياً.'));
 if(!L.length){v.appendChild(c);return empty(v)}
 L.forEach(function(b){var d=el('div','bk'),h=el('div','bkh');h.appendChild(el('span','',(b.locked?'🔒 ':'')+b.name));h.appendChild(pill(KIND[b.kind]||b.kind));d.appendChild(h);
  d.appendChild(el('div','bkm','📅 '+dt(b.ts)+' • 👤 '+who(b)));
  var n=document.createElement('input');n.value=b.name;n.maxLength=60;d.appendChild(n);
  var a=el('div','acts');
  a.appendChild(btn('✏️ حفظ الاسم','alt',function(){api('POST',B+'rename',{id:b.id,name:n.value}).then(function(r){toast(r.ok?'✅ تم':r.error);if(r.ok)go(5)})}));
  a.appendChild(btn(b.locked?'🔓 فك الحماية':'🔒 حماية من الحذف','alt',function(){api('POST',B+'lock',{id:b.id,on:!b.locked}).then(function(r){toast(r.ok?'✅ تم':r.error);if(r.ok)go(5)})}));
  var dl=el('a','btn alt sm','⬇️ تنزيل الملف');dl.href=B+'download/'+b.id;a.appendChild(dl);
  var del=el('button','btn alt sm','🗑️ حذف');del.type='button';var armed=false;
  if(b.locked||!S.can_delete){del.disabled=true;del.title=b.locked?'النسخة محمية':'الحذف لمالك السيرفر'}
  del.onclick=function(){if(!armed){armed=true;del.textContent='⚠️ اضغط للتأكيد';setTimeout(function(){armed=false;del.textContent='🗑️ حذف'},4000);return}
   api('POST',B+'delete',{id:b.id}).then(function(r){toast(r.ok?'🗑️ انحذفت':r.error);if(r.ok)go(5)})};
  a.appendChild(del);d.appendChild(a);
  if(b.locked)d.appendChild(el('div','muted','🔒 محمية: فك الحماية أول عشان تحذفها.'));
  else if(!S.can_delete)d.appendChild(el('div','muted','الحذف لمالك السيرفر فقط (قابل للتغيير من الإعدادات).'));
  c.appendChild(d)});
 v.appendChild(c)}

/* ---------- 6 السجل ---------- */
function vLogs(v){
 var c=el('div','card'),kind='',before=0;c.appendChild(el('h3','','6️⃣ سجل العمليات'));
 var fil=el('div','steps'),list2=el('div',''),more=el('button','btn alt wide','تحميل المزيد');more.type='button';more.style.display='none';more.style.marginTop='10px';
 [['','الكل']].concat(Object.keys(OPL).map(function(k){return [k,OPL[k]]})).forEach(function(p,ix){var b=el('button','stb'+(ix===0?' on':''),p[1]);b.type='button';
  b.onclick=function(){kind=p[0];[].forEach.call(fil.children,function(x){x.classList.remove('on')});b.classList.add('on');ld(true)};fil.appendChild(b)});
 function row(x){var d=el('div','bk'),h=el('div','bkh');h.appendChild(el('span','',OPL[x.kind]||x.kind));var s=STL[x.status]||[x.status,''];h.appendChild(pill(s[0],s[1]));d.appendChild(h);
  var t='📅 '+dt(x.ts)+'\n👤 '+(x.by||'—')+(x.backup?'\n💾 '+x.backup:'');
  if(x.kind==='restore'&&x.done)t+='\n⏱️ انتهت: '+dt(x.done);
  d.appendChild(el('div','bkm',t));d.lastChild.style.whiteSpace='pre-wrap';if(x.detail)d.appendChild(el('div','bkm',x.detail));return d}
 function ld(reset){if(reset){before=0;list2.textContent=''}
  api('GET',B+'ops?kind='+kind+'&before='+before).then(function(r){if(!r.ok){toast(r.error);return}
   r.items.forEach(function(x){list2.appendChild(row(x));before=x.id});if(!r.items.length&&reset)list2.appendChild(el('div','muted','ما فيه عمليات.'));more.style.display=r.more?'block':'none'})}
 more.onclick=function(){ld(false)};c.appendChild(fil);c.appendChild(list2);c.appendChild(more);v.appendChild(c);ld(true)}

/* ---------- الإعدادات ---------- */
function vSettings(v){
 var o=JSON.parse(JSON.stringify(ST)),c=el('div','card');c.appendChild(el('h3','','⚙️ إعدادات النسخ'));
 c.appendChild(el('label','','أقصى عدد نسخ محفوظة (الأقدم ينحذف، المحمية ما تنحذف)'));
 var n=document.createElement('input');n.type='number';n.min=3;n.max=50;n.value=o.max_keep;n.oninput=function(){o.max_keep=n.value};c.appendChild(n);
 c.appendChild(sw('نسخ تلقائي',o.auto_on,function(x){o.auto_on=x}));
 c.appendChild(el('label','','كل كم ساعة؟'));
 c.appendChild(sel([[6,'6 ساعات'],[12,'12 ساعة'],[24,'يوم'],[72,'3 أيام'],[168,'أسبوع']],o.auto_hours,function(x){o.auto_hours=+x}));
 c.appendChild(sw('حفظ رتب الأعضاء افتراضياً',o.inc_members,function(x){o.inc_members=x}));
 c.appendChild(sw('حفظ المحظورين افتراضياً',o.inc_bans,function(x){o.inc_bans=x}));
 var p=el('div','card');p.appendChild(el('h3','','🔐 الصلاحيات (لمالك السيرفر فقط)'));
 p.appendChild(sw('يقدر الأدمن يحذف النسخ',o.admins_delete,function(x){o.admins_delete=x},!S.owner));
 p.appendChild(sw('يقدر الأدمن يستعيد نسخة',o.admins_restore,function(x){o.admins_restore=x},!S.owner));
 if(!S.owner)p.appendChild(el('div','muted','تغيير هذي الخيارات لمالك السيرفر بس.'));
 var b=el('button','btn wide','💾 حفظ');b.type='button';b.onclick=function(){b.disabled=true;api('POST',B+'settings',o).then(function(r){b.disabled=false;toast(r.ok?'✅ تم الحفظ':r.error);if(r.ok){ST=r.settings;S.can_delete=r.can_delete;S.can_restore=r.can_restore}})};
 v.appendChild(c);v.appendChild(p);v.appendChild(b)}

go(RUNNING_START?3:1);
})();
</script>
"""


def register_web(app, cog):
    import dashboard as D
    from fastapi import Request
    from fastapi.responses import JSONResponse, RedirectResponse, Response

    bot, e, jerr = cog.bot, D.e, D.jerr
    add_section_card(D)

    async def jg(request: Request, gid: int, write: bool):
        sess = D.get_session(request)
        if not sess:
            return None, None, None, jerr("انتهت الجلسة، سجّل دخول من جديد.", 401)
        guild = bot.get_guild(gid)
        if guild is None or str(gid) not in sess["guilds"]:
            return None, None, None, jerr("ما عندك صلاحية على هذا السيرفر.", 403)
        owner = sess["uid"] == guild.owner_id
        admin = owner
        if not owner:
            m = await cog.member_of(guild, sess["uid"])
            admin = bool(m and m.guild_permissions.administrator)
        if not admin:
            return None, None, None, jerr("قسم النسخ الاحتياطي لأصحاب Administrator فقط.", 403)
        if write and not D.csrf_ok(sess, request.headers.get("x-csrf", "")):
            return None, None, None, jerr("انتهت الجلسة، حدّث الصفحة.", 403)
        st = await cog.settings(gid)
        perm = {"owner": owner, "restore": owner or st["admins_restore"], "delete": owner or st["admins_delete"]}
        return sess, guild, perm, None

    def who(sess):
        return (sess["uid"], sess["user"])

    @app.get("/g/{gid}/backups")
    async def b_page(request: Request, gid: int):
        sess = D.get_session(request)
        if not sess:
            return RedirectResponse("/")
        guild = bot.get_guild(gid)
        back = f'<a class="btn" href="/g/{gid}">رجوع</a>'
        if guild is None or str(gid) not in sess["guilds"]:
            return D.app_page(sess, "ممنوع", '<div class="card err">ما عندك صلاحية على هذا السيرفر.</div>' + back, 403)
        owner = sess["uid"] == guild.owner_id
        m = None if owner else await cog.member_of(guild, sess["uid"])
        if not (owner or (m and m.guild_permissions.administrator)):
            return D.app_page(sess, "ممنوع", '<div class="card err">قسم النسخ الاحتياطي لأصحاب Administrator فقط.</div>' + back, 403)
        if sess.get("gid") != gid:
            sess["gid"] = gid
            D.remember(request, sess)
        st = await cog.settings(gid)
        init = {"gid": str(gid), "csrf": sess["csrf"], "owner": owner, "server_name": guild.name, "settings": st,
                "can_restore": owner or st["admins_restore"], "can_delete": owner or st["admins_delete"]}
        body = (f"<style>{BCSS}</style>" + PAGE.replace("__GID__", str(gid)).replace("__INIT__", D.json_for_script(init))
                .replace("RUNNING_START", "(" + ("true" if gid in cog.running else "false") + ")"))
        return D.app_page(sess, "النسخ الاحتياطي", body)

    @app.get("/api/{gid}/backups/list")
    async def b_list(request: Request, gid: int):
        sess, guild, perm, deny = await jg(request, gid, False)
        if deny:
            return deny
        rows = await cog.list_rows(gid)
        return JSONResponse({"ok": True, "items": [cog.row_client(r) for r in rows], "settings": await cog.settings(gid),
                             "running": cog.prog.get(gid) if gid in cog.running else None})

    @app.post("/api/{gid}/backups/create")
    async def b_create(request: Request, gid: int):
        sess, guild, perm, deny = await jg(request, gid, True)
        if deny:
            return deny
        d = await D.read_json(request) or {}
        if gid in cog.running:
            return jerr("فيه استعادة شغالة الحين.")
        try:
            item = await cog.create(guild, str(d.get("name", "")), who(sess), "manual", bool(d.get("members")), bool(d.get("bans")))
        except Exception as ex:
            log.exception("فشل إنشاء النسخة")
            await cog.op(gid, "create", who(sess), "fail", str(ex)[:200])
            return jerr("فشل إنشاء النسخة.")
        await cog.op(gid, "create", who(sess), "ok",
                     f"{item['roles']} رتبة • {item['channels']} روم • {item['members']} عضو برتب • {item['bans']} محظور",
                     item["id"], item["name"])
        return JSONResponse({"ok": True, "item": item})

    @app.get("/api/{gid}/backups/info/{bid}")
    async def b_info(request: Request, gid: int, bid: int):
        sess, guild, perm, deny = await jg(request, gid, False)
        if deny:
            return deny
        r = await cog.get_row(gid, bid)
        if not r:
            return jerr("النسخة مو موجودة.", 404)
        s = unpack(r["data"])
        gs = s["guild"]
        settings = [[lab, str(show_gs(s, k, gs.get(k)))] for k, lab in GS]
        roles = [{"name": x["name"], "color": f"#{x['color']:06x}" if x["color"] else "#99aab5",
                  "perms": bin(x["permissions"]).count("1"), "admin": bool(x["permissions"] & 8), "hoist": x["hoist"]}
                 for x in sorted(s["roles"], key=lambda z: -z["position"])]
        tree = []
        top = sorted([c for c in s["channels"] if not c["parent"] and c["type"] != "category"], key=lambda c: c["position"])
        icon = {"text": "#", "news": "📢", "voice": "🔊", "stage_voice": "🎙️", "forum": "💬"}
        if top:
            tree.append({"name": "بدون كاتيقوري", "children": [f"{icon.get(c['type'], '#')} {c['name']}" for c in top]})
        for cat in sorted((c for c in s["channels"] if c["type"] == "category"), key=lambda c: c["position"]):
            kids = sorted((c for c in s["channels"] if c["parent"] == cat["id"]), key=lambda c: c["position"])
            tree.append({"name": "📁 " + cat["name"], "children": [f"{icon.get(c['type'], '#')} {c['name']}" for c in kids]})
        return JSONResponse({"ok": True, "info": {"name": r["name"], "ts": r["ts"], "by": r["by_name"], "kind": r["kind"],
                                                  "size": r["size"], "members": len(s["members"]), "bans": len(s["bans"]),
                                                  "settings": settings, "roles": roles, "tree": tree,
                                                  "channels_count": len(s["channels"])}})

    @app.post("/api/{gid}/backups/rename")
    async def b_rename(request: Request, gid: int):
        sess, guild, perm, deny = await jg(request, gid, True)
        if deny:
            return deny
        d = await D.read_json(request) or {}
        r = await cog.get_row(gid, _i(d.get("id")))
        name = str(d.get("name", "")).strip()[:60]
        if not r or not name:
            return jerr("اكتب اسم صحيح.")
        await bot.db.conn.execute("UPDATE bk_backups SET name = ? WHERE id = ?", (name, r["id"]))
        await bot.db.conn.commit()
        await cog.op(gid, "rename", who(sess), "ok", f"{r['name']} ← {name}", r["id"], name)
        return JSONResponse({"ok": True})

    @app.post("/api/{gid}/backups/lock")
    async def b_lock(request: Request, gid: int):
        sess, guild, perm, deny = await jg(request, gid, True)
        if deny:
            return deny
        d = await D.read_json(request) or {}
        r = await cog.get_row(gid, _i(d.get("id")))
        if not r:
            return jerr("النسخة مو موجودة.")
        on = bool(d.get("on"))
        await bot.db.conn.execute("UPDATE bk_backups SET locked = ? WHERE id = ?", (int(on), r["id"]))
        await bot.db.conn.commit()
        await cog.op(gid, "lock", who(sess), "ok", "تفعيل الحماية من الحذف" if on else "فك الحماية", r["id"], r["name"])
        return JSONResponse({"ok": True})

    @app.post("/api/{gid}/backups/delete")
    async def b_delete(request: Request, gid: int):
        sess, guild, perm, deny = await jg(request, gid, True)
        if deny:
            return deny
        if not perm["delete"]:
            return jerr("الحذف لمالك السيرفر فقط.", 403)
        d = await D.read_json(request) or {}
        r = await cog.get_row(gid, _i(d.get("id")))
        if not r:
            return jerr("النسخة مو موجودة.")
        if r["locked"]:
            return jerr("النسخة محمية من الحذف. فك الحماية أول.")
        await bot.db.conn.execute("DELETE FROM bk_backups WHERE id = ?", (r["id"],))
        await bot.db.conn.commit()
        await cog.op(gid, "delete", who(sess), "ok", "", r["id"], r["name"])
        return JSONResponse({"ok": True})

    @app.get("/api/{gid}/backups/download/{bid}")
    async def b_download(request: Request, gid: int, bid: int):
        sess, guild, perm, deny = await jg(request, gid, False)
        if deny:
            return deny
        r = await cog.get_row(gid, bid)
        if not r:
            return jerr("النسخة مو موجودة.", 404)
        await cog.op(gid, "download", who(sess), "ok", "", r["id"], r["name"])
        data = json.dumps(unpack(r["data"]), ensure_ascii=False, indent=1).encode("utf-8")
        return Response(data, media_type="application/json", headers={
            "Content-Disposition": f'attachment; filename="backup-{gid}-{bid}.json"', "Cache-Control": "no-store"})

    @app.get("/api/{gid}/backups/compare")
    async def b_compare(request: Request, gid: int, a: str = "", b: str = ""):
        sess, guild, perm, deny = await jg(request, gid, False)
        if deny:
            return deny
        if a == "current" or not a:
            return jerr("اختر النسخة الأولى.")
        sa, ma = await cog.snap_of(guild, a)
        sb, mb = await cog.snap_of(guild, b)
        if sa is None or sb is None:
            return jerr("إحدى النسختين مو موجودة.")
        cur = await bot.db.conn.execute(
            "SELECT id, name, ts, roles, channels FROM bk_backups WHERE guild_id = ? ORDER BY ts ASC LIMIT 100", (gid,))
        rows, tl, pr, pc = [dict(x) for x in await cur.fetchall()], [], None, None
        for x in rows:
            tl.append({"name": x["name"], "ts": x["ts"], "roles": x["roles"], "channels": x["channels"],
                       "dr": 0 if pr is None else x["roles"] - pr, "dc": 0 if pc is None else x["channels"] - pc})
            pr, pc = x["roles"], x["channels"]
        return JSONResponse({"ok": True, "a": ma, "b": mb, "delta": mb["ts"] - ma["ts"],
                             "diff": compare(sa, sb), "timeline": tl})

    @app.post("/api/{gid}/backups/restore")
    async def b_restore(request: Request, gid: int):
        sess, guild, perm, deny = await jg(request, gid, True)
        if deny:
            return deny
        if not perm["restore"]:
            return jerr("الاستعادة لمالك السيرفر فقط.", 403)
        d = await D.read_json(request) or {}
        if str(d.get("confirm", "")).strip().casefold() != guild.name.strip().casefold():
            return jerr("اكتب اسم السيرفر بالضبط للتأكيد.")
        opts = {"settings": bool(d.get("settings")), "members": bool(d.get("members")), "bans": bool(d.get("bans"))}
        err = await cog.start_restore(guild, _i(d.get("id")), opts, who(sess))
        return jerr(err) if err else JSONResponse({"ok": True})

    @app.get("/api/{gid}/backups/status")
    async def b_status(request: Request, gid: int):
        sess, guild, perm, deny = await jg(request, gid, False)
        if deny:
            return deny
        return JSONResponse({"ok": True, "s": cog.prog.get(gid)})

    @app.get("/api/{gid}/backups/ops")
    async def b_ops(request: Request, gid: int, kind: str = "", before: int = 0):
        sess, guild, perm, deny = await jg(request, gid, False)
        if deny:
            return deny
        items, more = await cog.ops(gid, kind[:12], max(before, 0))
        return JSONResponse({"ok": True, "items": items, "more": more})

    @app.post("/api/{gid}/backups/settings")
    async def b_settings(request: Request, gid: int):
        sess, guild, perm, deny = await jg(request, gid, True)
        if deny:
            return deny
        d = await D.read_json(request)
        if d is None:
            return jerr("بيانات غير صحيحة.")
        old = await cog.settings(gid)
        new = norm_settings(d)
        if not perm["owner"]:
            new["admins_delete"], new["admins_restore"] = old["admins_delete"], old["admins_restore"]
        await cog.save_settings(gid, new)
        await cog.prune(gid)
        await cog.op(gid, "settings", who(sess), "ok", "تعديل إعدادات النسخ")
        return JSONResponse({"ok": True, "settings": new, "can_delete": perm["owner"] or new["admins_delete"],
                             "can_restore": perm["owner"] or new["admins_restore"]})
