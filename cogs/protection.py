import asyncio
import copy
import json
import logging
import re
import time
from collections import defaultdict, deque
from datetime import datetime, timedelta
from urllib.parse import urlparse

import discord
from discord.ext import commands, tasks

log = logging.getLogger("bot")
NOMENT = discord.AllowedMentions.none()

SQL = """
CREATE TABLE IF NOT EXISTS prot_settings (guild_id INTEGER PRIMARY KEY, data TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS prot_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT, guild_id INTEGER NOT NULL, ts REAL NOT NULL,
    section TEXT NOT NULL, event TEXT NOT NULL, actor_id INTEGER, actor_name TEXT,
    action TEXT, reason TEXT, detail TEXT, undo TEXT, undone INTEGER DEFAULT 0);
CREATE INDEX IF NOT EXISTS prot_logs_g ON prot_logs (guild_id, id DESC);
CREATE TABLE IF NOT EXISTS prot_state (
    guild_id INTEGER PRIMARY KEY, active INTEGER DEFAULT 0, since REAL,
    by_name TEXT, status TEXT, paused INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS prot_lock (
    guild_id INTEGER NOT NULL, channel_id INTEGER NOT NULL, data TEXT NOT NULL,
    PRIMARY KEY (guild_id, channel_id));
"""


# ====================== تعريف الأقسام والحقول ======================
def F(k, t, label, d, **kw):
    return {"k": k, "t": t, "label": label, "d": d, **kw}


ACT = [["delete", "حذف الرسالة فقط"], ["timeout", "كتم مؤقت (Timeout)"], ["kick", "طرد"]]
ACT_JOIN = [["kick", "طرد"], ["timeout", "كتم مؤقت"], ["ban", "حظر (قابل للتراجع)"]]

SCHEMA = {
    "spam": [
        {"title": "الكشف", "fields": [
            F("enabled", "toggle", "تفعيل مضاد السبام", True),
            F("flood_msgs", "number", "عدد الرسائل", 5, min=2, max=20),
            F("flood_secs", "number", "خلال كم ثانية", 5, min=2, max=60),
            F("dup_on", "toggle", "منع الرسائل المكررة", True),
            F("dup_count", "number", "عدد التكرار", 3, min=2, max=10),
            F("mention_on", "toggle", "منع المنشن الجماعي", True),
            F("mention_max", "number", "أقصى منشنات في الرسالة", 5, min=2, max=30)]},
        {"title": "الإجراء", "fields": [
            F("action", "select", "العقوبة", "timeout", opts=ACT),
            F("strikes", "number", "المخالفات قبل العقوبة", 3, min=1, max=10),
            F("strike_secs", "number", "نافذة احتساب المخالفات (ثانية)", 300, min=30, max=3600),
            F("minutes", "number", "مدة الكتم (دقائق)", 10, min=1, max=40320),
            F("warn", "toggle", "تنبيه العضو في الروم", True)]}],
    "raid": [
        {"title": "الكشف", "fields": [
            F("enabled", "toggle", "تفعيل مضاد الريد", True),
            F("joins", "number", "عدد الداخلين", 8, min=3, max=50),
            F("secs", "number", "خلال كم ثانية", 10, min=3, max=120),
            F("cooldown", "number", "مدة وضع الريد بعد الكشف (ثانية)", 120, min=30, max=900)]},
        {"title": "الإجراء", "fields": [
            F("action", "select", "الإجراء ضد الداخلين", "kick", opts=ACT_JOIN),
            F("minutes", "number", "مدة الكتم (دقائق)", 60, min=1, max=40320)]},
        {"title": "الحسابات الجديدة", "fields": [
            F("age_on", "toggle", "منع الحسابات الجديدة", False),
            F("age_days", "number", "أقل عمر للحساب (أيام)", 7, min=1, max=365),
            F("age_action", "select", "الإجراء", "kick", opts=ACT_JOIN)]}],
    "links": [
        {"title": "الكشف", "fields": [
            F("enabled", "toggle", "تفعيل فلترة الروابط", True),
            F("mode", "select", "وش يتمنع؟", "all",
              opts=[["all", "أي رابط مهما كان"], ["invites", "دعوات ديسكورد فقط"]]),
            F("bare", "toggle", "كشف الروابط بدون http (مثل site.com)", True),
            F("allow_domains", "textarea", "نطاقات مسموحة (كل نطاق في سطر)", "",
              hint="مثال: youtube.com. اتركها فاضية لمنع كل الروابط.", max=1500),
            F("allow_roles", "roles", "رتب مسموح لها بإرسال الروابط", [])]},
        {"title": "الإجراء", "fields": [
            F("action", "select", "العقوبة", "timeout", opts=ACT),
            F("minutes", "number", "مدة الكتم (دقائق)", 10, min=1, max=40320),
            F("strikes", "number", "المخالفات قبل العقوبة (1 = فوراً)", 1, min=1, max=10),
            F("warn", "toggle", "تنبيه العضو في الروم", True)]}],
    "words": [
        {"title": "الكلمات", "fields": [
            F("enabled", "toggle", "تفعيل الكلمات الممنوعة", False),
            F("list", "textarea", "الكلمات الممنوعة (كل كلمة في سطر)", "",
              hint="تُكشف حتى لو كانت داخل كلمة ثانية. الحروف الكبيرة والصغيرة سواء.", max=3000)]},
        {"title": "الإجراء", "fields": [
            F("action", "select", "العقوبة", "delete", opts=ACT),
            F("minutes", "number", "مدة الكتم (دقائق)", 10, min=1, max=40320),
            F("strikes", "number", "المخالفات قبل العقوبة", 3, min=1, max=10),
            F("warn", "toggle", "تنبيه العضو في الروم", True)]}],
    "nuke": [
        {"title": "الكشف", "fields": [
            F("enabled", "toggle", "تفعيل حماية السيرفر", True),
            F("secs", "number", "النافذة الزمنية (ثانية)", 30, min=10, max=300),
            F("ch_del", "number", "حذف رومات (العدد)", 2, min=1, max=10),
            F("role_del", "number", "حذف رتب (العدد)", 2, min=1, max=10),
            F("bans", "number", "حظر أعضاء (العدد)", 3, min=1, max=20),
            F("kicks", "number", "طرد أعضاء (العدد)", 3, min=1, max=20),
            F("bot_add", "toggle", "منع إضافة البوتات من غير الموثوقين", True)]},
        {"title": "الإجراء ضد المنفّذ", "fields": [
            F("action", "select", "الإجراء", "strip",
              opts=[["strip", "سحب الرتب الخطيرة (قابل للتراجع)"], ["kick", "طرد"],
                    ["ban", "حظر (قابل للتراجع)"]])]}],
    "exempt": [
        {"title": "السبام والروابط والريد", "fields": [
            F("admins", "toggle", "إعفاء من لديه صلاحية Administrator", True),
            F("roles", "roles", "رتب معفاة", []),
            F("users", "ids", "أعضاء معفيون (آيدي في كل سطر)", []),
            F("channels", "channels", "رومات معفاة (يشمل الكاتيقوري)", [])]},
        {"title": "الموثوقون (حماية السيرفر)", "fields": [
            F("trusted_roles", "roles", "رتب موثوقة", [],
              hint="مالك السيرفر موثوق دايماً. الأدمن غير الموثوق يتراقب."),
            F("trusted_users", "ids", "أعضاء موثوقون (آيدي في كل سطر)", [])]}],
    "logs": [
        {"title": "الإعدادات", "fields": [
            F("enabled", "toggle", "تسجيل الأحداث", True),
            F("send", "toggle", "إرسال الأحداث لروم اللوق", True),
            F("channel", "channel", "روم اللوق", 0),
            F("settings_log", "toggle", "تسجيل من غيّر الإعدادات", True),
            F("keep_days", "number", "مدة الاحتفاظ بالسجل (أيام)", 30, min=7, max=180)]}],
    "emergency": [
        {"title": "وش يصير لما تفعّل الطوارئ؟", "fields": [
            F("lock", "toggle", "قفل الرومات النصية عن الجميع", True),
            F("talk_roles", "roles", "رتب تقدر تكتب وقت الطوارئ", []),
            F("keep_open", "channels", "رومات تبقى مفتوحة", []),
            F("invites", "toggle", "إيقاف الدعوات مؤقتاً", True),
            F("tighten", "toggle", "تشديد إعدادات الحماية تلقائياً", True),
            F("block_joins", "toggle", "طرد أي عضو يدخل أثناء الطوارئ", False),
            F("announce", "toggle", "إعلان البداية والنهاية في روم اللوق", True)]}],
}
ORDER = ["spam", "raid", "links", "words", "nuke", "exempt", "logs", "emergency"]
FIELDS = {s: [f for g in SCHEMA[s] for f in g["fields"]] for s in ORDER}
SEC_META = [
    ("spam", "💬", "مضاد السبام", "إغراق الرسائل والتكرار والمنشن الجماعي"),
    ("raid", "🚨", "مضاد الريد", "دخول أعداد كبيرة فجأة والحسابات الجديدة"),
    ("links", "🔗", "فلترة الروابط", "منع الروابط وكتم من يرسلها"),
    ("words", "🚫", "الكلمات الممنوعة", "حذف ومعاقبة من يكتب كلمات ممنوعة"),
    ("nuke", "🏰", "حماية السيرفر", "حذف الرومات والرتب والحظر الجماعي"),
    ("exempt", "✅", "الاستثناءات", "رتب وأعضاء ورومات معفاة وموثوقة"),
    ("logs", "📜", "سجلات الحماية", "كل الأحداث مع البحث والتراجع"),
    ("emergency", "🆘", "مركز الطوارئ", "قفل مؤقت وتشديد الحماية"),
]
SECLABEL = {"spam": "💬 السبام", "raid": "🚨 الريد", "links": "🔗 الروابط", "words": "🚫 الكلمات",
            "nuke": "🏰 حماية السيرفر", "emergency": "🆘 الطوارئ", "settings": "⚙️ الإعدادات"}
EVLABEL = {"violation": "مخالفة", "detected": "اكتشاف هجوم", "raid_action": "إجراء ضد داخل",
           "new_account": "حساب جديد", "join_blocked": "منع دخول", "nuke": "هجوم على السيرفر",
           "bot_blocked": "بوت غير مصرّح", "settings": "تغيير إعدادات", "undo": "تراجع",
           "on": "تفعيل", "off": "إيقاف"}
COLORS = {"words": 0x9B59B6, "spam": 0xF1C40F, "raid": 0xE74C3C, "links": 0xE67E22, "nuke": 0x992D22,
          "emergency": 0xE91E63, "settings": 0x3498DB}
WARN = {"words": "ممنوع استخدام هذي الكلمة هنا.", "spam": "تمهّل، لا ترسل رسائل بسرعة أو متكررة.", "links": "ممنوع إرسال الروابط هنا."}
DANGEROUS = ("administrator", "manage_guild", "manage_roles", "manage_channels",
             "manage_webhooks", "ban_members", "kick_members")


def _i(v, d=0) -> int:
    try:
        return int(v)
    except (TypeError, ValueError):
        return d


def parse_ids(v) -> list:
    text = " ".join(str(x) for x in v) if isinstance(v, list) else str(v or "")
    out = []
    for x in re.findall(r"\d{15,20}", text):
        n = int(x)
        if n not in out:
            out.append(n)
    return out[:50]


def clean_domains(v) -> str:
    out = []
    for line in str(v or "").splitlines():
        d = re.sub(r"^[a-z]+://", "", line.strip().lower()).split("/")[0].split("?")[0]
        if d.startswith("www."):
            d = d[4:]
        if re.fullmatch(r"[a-z0-9.\-]{3,100}", d) and "." in d and d not in out:
            out.append(d)
    return "\n".join(out[:50])


def coerce(f, v):
    t, d = f["t"], f["d"]
    if t == "toggle":
        return bool(v)
    if t == "number":
        return max(f["min"], min(f["max"], _i(v, d)))
    if t == "select":
        return v if v in [o[0] for o in f["opts"]] else d
    if t == "channel":
        return _i(v)
    if t in ("channels", "roles", "ids"):
        return parse_ids(v)
    s = str(v if v is not None else "").strip()[: f.get("max", 200 if t == "text" else 2000)]
    return clean_domains(s) if f["k"] == "allow_domains" else s


def normalize_all(raw) -> dict:
    raw = raw if isinstance(raw, dict) else {}
    out = {"master": bool(raw.get("master", False))}
    for sec in ORDER:
        src = raw.get(sec) if isinstance(raw.get(sec), dict) else {}
        out[sec] = {f["k"]: coerce(f, src.get(f["k"], f["d"])) for f in FIELDS[sec]}
    return out


def clean_sec(sec, data, old, guild) -> dict:
    chans = {c.id for c in guild.text_channels}
    cats = {c.id for c in guild.categories}
    roles = {r.id for r in guild.roles if not r.is_default()}
    out = {}
    for f in FIELDS[sec]:
        v = coerce(f, data.get(f["k"], old[f["k"]]))
        if f["t"] == "channel":
            v = v if v in chans else 0
        elif f["t"] == "channels":
            v = [x for x in v if x in chans or x in cats]
        elif f["t"] == "roles":
            v = [x for x in v if x in roles]
        out[f["k"]] = v
    return out


def to_client(sec, vals) -> dict:
    out = {}
    for f in FIELDS[sec]:
        v = vals[f["k"]]
        if f["t"] == "channel":
            v = str(v) if v else "0"
        elif f["t"] in ("channels", "roles"):
            v = [str(x) for x in v]
        elif f["t"] == "ids":
            v = "\n".join(str(x) for x in v)
        out[f["k"]] = v
    return out


def short(f, v) -> str:
    if f["t"] == "toggle":
        return "مفعّل" if v else "معطّل"
    if isinstance(v, list):
        return f"{len(v)} عنصر"
    if f["t"] == "select":
        return next((o[1] for o in f["opts"] if o[0] == v), str(v))
    if f["t"] == "channel":
        return f"<#{v}>" if v else "بدون"
    return (str(v)[:40] or "فاضي")


def diff(sec, old, new) -> str:
    rows = [f"{f['label']}: {short(f, old[f['k']])} ← {short(f, new[f['k']])}"
            for f in FIELDS[sec] if old[f["k"]] != new[f["k"]]]
    return "\n".join(rows[:12])


def fmt_min(m: int) -> str:
    if m % 1440 == 0:
        return f"{m // 1440} يوم"
    if m % 60 == 0:
        return f"{m // 60} ساعة"
    return f"{m} دقيقة"


# ====================== كشف الروابط ======================
ZW = {ord(c): None for c in "\u200b\u200c\u200d\u2060\ufeff\u00ad"}
TLDS = ("com|net|org|io|gg|me|co|tv|xyz|info|app|dev|link|site|online|club|store|shop|top|ly|cc|ru|cn|"
        "sa|ae|eg|kw|us|uk|de|fr|tech|fun|vip|cloud|ws|gl|tk|ml|ga|cf|gq|biz|click|icu|cyou|buzz|moe|wtf")
INVITE_RE = re.compile(r"(?i)(?:discord\s*\.\s*gg|discord(?:app)?\s*\.\s*com\s*/\s*invite|"
                       r"discord\s*\.\s*me|dsc\s*\.\s*gg)\s*/\s*[\w\-]+")
SCHEME_RE = re.compile(r"(?i)\b(?:https?|ftp|wss?)://[^\s<>\"'|]+")
WWW_RE = re.compile(r"(?i)(?<![\w.])www\.[a-z0-9\-]+(?:\.[a-z0-9\-]+)*[^\s<>\"'|]*")
BARE_RE = re.compile(r"(?i)(?<![\w@./\-])((?:[a-z0-9](?:[a-z0-9\-]{0,61}[a-z0-9])?\.)+(?:" + TLDS +
                     r"))(?![\w\-])(?::\d+)?(?:[/?#][^\s<>\"'|]*)?")


def host_of(s: str) -> str:
    s = s.strip().rstrip(").,;!?]}>'\"")
    if "://" not in s:
        s = "http://" + s
    try:
        h = urlparse(s).hostname or ""
    except ValueError:
        return ""
    h = h.lower().strip(".")
    return h[4:] if h.startswith("www.") else h


def find_links(text: str, bare: bool = True):
    t = (text or "").translate(ZW)
    hosts, invite = [], False
    if INVITE_RE.search(t):
        invite = True
        hosts.append("discord.gg")
    for rx in (SCHEME_RE, WWW_RE):
        for m in rx.finditer(t):
            h = host_of(m.group(0))
            if h:
                hosts.append(h)
    if bare:
        for m in BARE_RE.finditer(t):
            h = host_of(m.group(1))
            if h:
                hosts.append(h)
    return hosts, invite


# ====================== الكوج ======================
class Protection(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.cache = {}
        self.emerg = {}
        self.msgs = defaultdict(lambda: deque(maxlen=30))
        self.strikes = defaultdict(list)
        self.joins = defaultdict(deque)
        self.raid_until = {}
        self.nuke = defaultdict(deque)
        self.throttle = {}
        self.warned = {}
        self.bg = set()
        self.tick = 0

    async def cog_load(self):
        db = self.bot.db.conn
        await db.executescript(SQL)
        await db.commit()
        cur = await db.execute("SELECT guild_id, active FROM prot_state")
        for r in await cur.fetchall():
            self.emerg[r["guild_id"]] = bool(r["active"])
        self.housekeeping.start()
        web = getattr(self.bot, "web", None)
        if web is not None:
            register_web(web, self)

    async def cog_unload(self):
        self.housekeeping.cancel()

    def spawn(self, coro):
        t = asyncio.create_task(coro)
        self.bg.add(t)
        t.add_done_callback(self.bg.discard)

    # ---------- الإعدادات ----------
    async def cfg(self, gid: int) -> dict:
        hit = self.cache.get(gid)
        if hit and time.monotonic() - hit[0] < 30:
            return hit[1]
        cur = await self.bot.db.conn.execute(
            "SELECT data FROM prot_settings WHERE guild_id = ?", (gid,))
        row = await cur.fetchone()
        raw = {}
        if row:
            try:
                raw = json.loads(row["data"])
            except ValueError:
                raw = {}
        c = normalize_all(raw)
        self.cache[gid] = (time.monotonic(), c)
        return c

    async def save_cfg(self, gid: int, c: dict):
        await self.bot.db.conn.execute(
            "INSERT INTO prot_settings (guild_id, data) VALUES (?, ?) "
            "ON CONFLICT(guild_id) DO UPDATE SET data = excluded.data",
            (gid, json.dumps(c, ensure_ascii=False)))
        await self.bot.db.conn.commit()
        self.cache[gid] = (time.monotonic(), c)

    def effective(self, gid: int, c: dict) -> dict:
        """أثناء الطوارئ (مع تفعيل التشديد) نشدد الأرقام تلقائياً"""
        if not (self.emerg.get(gid) and c["emergency"]["tighten"]):
            return c
        x = copy.deepcopy(c)
        sp, ln, rd, nk = x["spam"], x["links"], x["raid"], x["nuke"]
        sp.update(enabled=True, flood_msgs=min(sp["flood_msgs"], 3),
                  flood_secs=max(sp["flood_secs"], 6), dup_count=2, strikes=1,
                  mention_max=min(sp["mention_max"], 3))
        if sp["action"] == "delete":
            sp["action"] = "timeout"
        ln.update(enabled=True, mode="all", strikes=1, minutes=max(ln["minutes"], 60))
        if ln["action"] == "delete":
            ln["action"] = "timeout"
        rd.update(enabled=True, joins=min(rd["joins"], 4), age_on=True,
                  age_days=max(rd["age_days"], 14))
        nk.update(enabled=True, ch_del=1, role_del=1, bans=min(nk["bans"], 2),
                  kicks=min(nk["kicks"], 2))
        return x

    # ---------- الاستثناءات ----------
    @staticmethod
    def exempt(member, c, channel=None) -> bool:
        ex, g = c["exempt"], member.guild
        if member.id == g.owner_id or member.id in ex["users"]:
            return True
        if ex["admins"] and member.guild_permissions.administrator:
            return True
        if ex["roles"] and any(r.id in ex["roles"] for r in member.roles):
            return True
        if channel is not None and ex["channels"]:
            ids = {channel.id, getattr(channel, "parent_id", None),
                   getattr(channel, "category_id", None)}
            if ids & set(ex["channels"]):
                return True
        return False

    def trusted(self, guild, uid: int, c: dict) -> bool:
        ex = c["exempt"]
        if uid == guild.owner_id or uid == self.bot.user.id or uid in ex["trusted_users"]:
            return True
        m = guild.get_member(uid)
        return bool(m and ex["trusted_roles"] and any(r.id in ex["trusted_roles"] for r in m.roles))

    # ---------- الرسائل: روابط وسبام ----------
    @commands.Cog.listener()
    async def on_message(self, m: discord.Message):
        await self.inspect(m, False)

    @commands.Cog.listener()
    async def on_message_edit(self, before: discord.Message, after: discord.Message):
        if before.content != after.content:
            await self.inspect(after, True)

    async def inspect(self, m: discord.Message, edited: bool):
        if m.guild is None or m.author.bot or m.webhook_id or not isinstance(m.author, discord.Member):
            return
        c = await self.cfg(m.guild.id)
        if not c["master"]:
            return
        c = self.effective(m.guild.id, c)
        if self.exempt(m.author, c, m.channel):
            return
        try:
            if c["links"]["enabled"]:
                r = self.link_hit(m, c["links"])
                if r:
                    return await self.violation(m, c, "links", r)
            if c["words"]["enabled"]:
                r = self.word_hit(m, c["words"])
                if r:
                    return await self.violation(m, c, "words", r)
            if c["spam"]["enabled"] and not edited:
                r = self.spam_hit(m, c["spam"])
                if r:
                    await self.violation(m, c, "spam", r[0], r[1])
        except Exception:
            log.exception("خطأ في فحص الرسالة")

    def link_hit(self, m, s):
        if s["allow_roles"] and any(r.id in s["allow_roles"] for r in m.author.roles):
            return None
        text = m.content or ""
        snaps = getattr(m, "message_snapshots", None)
        if snaps:
            text += "\n" + "\n".join(getattr(x, "content", "") or "" for x in snaps)
        hosts, invite = find_links(text, s["bare"])
        if not hosts:
            return None
        if s["mode"] == "invites":
            if not invite:
                return None
            hosts = ["discord.gg"]
        allow = s["allow_domains"].split() if s["allow_domains"] else []
        if allow:
            hosts = [h for h in hosts if not any(h == a or h.endswith("." + a) for a in allow)]
            if not hosts:
                return None
        return "دعوة ديسكورد" if invite and s["mode"] == "invites" else f"رابط: {hosts[0][:60]}"

    def word_hit(self, m, s):
        text = (m.content or "").translate(ZW).lower()
        for w in s["list"].splitlines():
            w = w.strip().lower()
            if w and w in text:
                return "كلمة ممنوعة"
        return None

    def spam_hit(self, m, s):
        now = time.monotonic()
        q = self.msgs[(m.guild.id, m.author.id)]
        norm = " ".join((m.content or "").lower().split())
        q.append((now, m.id, m.channel.id, norm))
        recent = [x for x in q if now - x[0] <= s["flood_secs"]]
        if len(recent) >= s["flood_msgs"]:
            return "رسائل كثيرة بسرعة", [(x[1], x[2]) for x in recent]
        if s["dup_on"] and norm:
            dups = [x for x in q if now - x[0] <= 30 and x[3] == norm]
            if len(dups) >= s["dup_count"]:
                return "رسائل مكررة", [(x[1], x[2]) for x in dups]
        if s["mention_on"]:
            n = len({u.id for u in m.mentions}) + len(m.role_mentions) + (1 if m.mention_everyone else 0)
            if n >= s["mention_max"]:
                return "منشن جماعي", [(m.id, m.channel.id)]
        return None

    async def delete_msgs(self, m, pairs):
        by = defaultdict(list)
        by[m.channel.id].append(m.id)
        for mid, cid in pairs or []:
            by[cid].append(mid)
        failed = False
        for cid, mids in by.items():
            ch = m.guild.get_channel_or_thread(cid)
            if ch is None:
                continue
            mids = list(dict.fromkeys(mids))[:100]
            try:
                if len(mids) == 1:
                    await ch.get_partial_message(mids[0]).delete()
                else:
                    await ch.delete_messages([discord.Object(id=i) for i in mids])
            except discord.Forbidden:
                failed = True
            except discord.HTTPException:
                for i in mids:
                    try:
                        await ch.get_partial_message(i).delete()
                    except discord.Forbidden:
                        failed = True
                    except discord.HTTPException:
                        pass
        return "ما قدرت أحذف الرسالة (صلاحية إدارة الرسائل)" if failed else None

    async def warn(self, m, text):
        key = (m.guild.id, m.author.id)
        now = time.monotonic()
        if now - self.warned.get(key, 0) < 8:
            return
        self.warned[key] = now
        try:
            await m.channel.send(f"⚠️ {m.author.mention} {text}", delete_after=6,
                                 allowed_mentions=discord.AllowedMentions(users=[m.author]))
        except discord.HTTPException:
            pass

    async def violation(self, m, c, kind, reason, pairs=None):
        s, g, member = c[kind], m.guild, m.author
        note = await self.delete_msgs(m, pairs)
        if kind == "spam":
            self.msgs[(g.id, member.id)].clear()
        key = (g.id, member.id, kind)
        now = time.monotonic()
        st = [t for t in self.strikes[key] if now - t < s.get("strike_secs", 600)] + [now]
        result, undo = "حذف الرسالة", None
        if s["action"] != "delete" and len(st) >= s["strikes"]:
            st = []
            result, undo = await self.punish(member, s["action"], s["minutes"],
                                             f"{SECLABEL[kind]}: {reason}")
        elif s["action"] != "delete" and s["strikes"] > 1:
            result = f"حذف الرسالة (مخالفة {len(st)}/{s['strikes']})"
        self.strikes[key] = st
        if note:
            result += f" • {note}"
        if s["warn"]:
            await self.warn(m, WARN[kind])
        detail = f"#{getattr(m.channel, 'name', '?')} — {(m.content or '')[:180]}"
        await self.add_log(g, kind, "violation", member, result, reason, detail, undo)

    async def punish(self, member, action, minutes, reason):
        g = member.guild
        if member.id == g.owner_id or member.top_role >= g.me.top_role:
            return "تعذر (رتبته أعلى من البوت)", None
        if action == "timeout" and member.guild_permissions.administrator:
            return "تعذر (العضو أدمن، ما ينكتم)", None
        try:
            if action == "timeout":
                await member.timeout(timedelta(minutes=minutes), reason=reason)
                return f"كتم {fmt_min(minutes)}", {"type": "timeout", "user": member.id}
            if action == "kick":
                await member.kick(reason=reason)
                return "طرد", None
            if action == "ban":
                await member.ban(reason=reason, delete_message_seconds=0)
                return "حظر", {"type": "ban", "user": member.id}
        except discord.Forbidden:
            return "تعذر (صلاحيات البوت)", None
        except discord.HTTPException as ex:
            return f"تعذر ({ex.status})", None
        return "-", None

    # ---------- الدخول: ريد + حسابات جديدة + طوارئ ----------
    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member):
        if member.bot:
            return
        g = member.guild
        c = await self.cfg(g.id)
        if not c["master"]:
            return
        c = self.effective(g.id, c)
        if member.id in c["exempt"]["users"]:
            return
        try:
            if self.emerg.get(g.id) and c["emergency"]["block_joins"]:
                res, _ = await self.punish(member, "kick", 0, "وضع الطوارئ: منع الدخول")
                return await self.add_log(g, "emergency", "join_blocked", member, res, "دخل أثناء الطوارئ")
            r = c["raid"]
            if not r["enabled"]:
                return
            if r["age_on"]:
                age = (discord.utils.utcnow() - member.created_at).days
                if age < r["age_days"]:
                    res, undo = await self.punish(member, r["age_action"], r["minutes"], f"حساب جديد ({age} يوم)")
                    return await self.add_log(g, "raid", "new_account", member, res,
                                              f"عمر الحساب {age} يوم (الحد {r['age_days']})", undo=undo)
            now = time.monotonic()
            q = self.joins[g.id]
            q.append((now, member))
            while q and now - q[0][0] > r["secs"]:
                q.popleft()
            active = now < self.raid_until.get(g.id, 0)
            if len(q) >= r["joins"] and not active:
                self.raid_until[g.id] = now + r["cooldown"]
                batch = [mm for _, mm in q]
                q.clear()
                await self.add_log(g, "raid", "detected", None, "تفعيل وضع الريد",
                                   f"{len(batch)} عضو دخلوا خلال {r['secs']} ثانية")
                for mm in batch:
                    await self.raid_act(mm, r)
            elif active:
                await self.raid_act(member, r)
        except Exception:
            log.exception("خطأ في فحص الدخول")

    async def raid_act(self, member, r):
        res, undo = await self.punish(member, r["action"], r["minutes"], "مضاد الريد")
        await self.add_log(member.guild, "raid", "raid_action", member, res, "دخول جماعي", undo=undo)

    # ---------- حماية السيرفر (من سجل التدقيق) ----------
    @commands.Cog.listener()
    async def on_audit_log_entry_create(self, entry: discord.AuditLogEntry):
        g, ex = entry.guild, entry.user
        if ex is None:
            return
        c = await self.cfg(g.id)
        if not c["master"]:
            return
        c = self.effective(g.id, c)
        n = c["nuke"]
        if not n["enabled"]:
            return
        A = discord.AuditLogAction
        try:
            if entry.action == A.bot_add:
                if n["bot_add"] and not self.trusted(g, ex.id, c):
                    await self.block_bot(g, entry, c)
                return
            kind = {A.channel_delete: "ch_del", A.role_delete: "role_del",
                    A.ban: "bans", A.kick: "kicks"}.get(entry.action)
            if kind is None or self.trusted(g, ex.id, c):
                return
            now = time.monotonic()
            q = self.nuke[(g.id, ex.id, kind)]
            q.append(now)
            while q and now - q[0] > n["secs"]:
                q.popleft()
            if len(q) >= n[kind]:
                q.clear()
                await self.nuke_act(g, ex, kind, n)
        except Exception:
            log.exception("خطأ في حماية السيرفر")

    async def member_of(self, g, uid):
        m = g.get_member(uid)
        if m is None:
            try:
                m = await g.fetch_member(uid)
            except discord.HTTPException:
                return None
        return m

    async def block_bot(self, g, entry, c):
        bot_m = await self.member_of(g, getattr(entry.target, "id", 0))
        who = entry.user
        if bot_m is None:
            return
        res, _ = await self.punish(bot_m, "kick", 0, "حماية السيرفر: بوت من غير موثوق")
        await self.add_log(g, "nuke", "bot_blocked", who, f"طرد البوت {bot_m} — {res}",
                           "إضافة بوت من عضو غير موثوق", f"البوت: {bot_m} ({bot_m.id})")

    async def strip(self, member, reason):
        g = member.guild
        roles = [r for r in member.roles if not r.is_default() and not r.managed
                 and r < g.me.top_role and any(getattr(r.permissions, p) for p in DANGEROUS)]
        if not roles:
            return "تعذر (ما لقيت رتب أقدر أسحبها)", None
        try:
            await member.remove_roles(*roles, reason=reason)
        except discord.HTTPException:
            return "تعذر (صلاحيات البوت)", None
        return f"سحب {len(roles)} رتبة", {"type": "roles", "user": member.id, "roles": [r.id for r in roles]}

    async def nuke_act(self, g, ex, kind, n):
        label = {"ch_del": "حذف رومات", "role_del": "حذف رتب", "bans": "حظر أعضاء",
                 "kicks": "طرد أعضاء"}[kind]
        m = await self.member_of(g, ex.id)
        if m is None:
            return await self.add_log(g, "nuke", "nuke", ex, "تعذر (المنفّذ غير موجود)", f"{label} بشكل مكثف")
        reason = f"حماية السيرفر: {label} بشكل مكثف"
        if n["action"] == "strip" and not m.bot:
            res, undo = await self.strip(m, reason)
        else:
            res, undo = await self.punish(m, "ban" if n["action"] == "ban" else "kick", 0, reason)
        await self.add_log(g, "nuke", "nuke", m, res, f"{label} بشكل مكثف", undo=undo)

    # ---------- السجلات ----------
    async def add_log(self, guild, section, event, who, action, reason, detail="", undo=None):
        c = await self.cfg(guild.id)
        if not c["logs"]["enabled"]:
            return 0
        if isinstance(who, tuple):
            uid, uname = who
        elif who is not None:
            uid, uname = who.id, getattr(who, "display_name", None) or who.name
        else:
            uid, uname = None, ""
        cur = await self.bot.db.conn.execute(
            "INSERT INTO prot_logs (guild_id, ts, section, event, actor_id, actor_name, action, "
            "reason, detail, undo) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (guild.id, time.time(), section, event, uid, uname, action, reason, detail,
             json.dumps(undo) if undo else None))
        await self.bot.db.conn.commit()
        lid = cur.lastrowid
        lg = c["logs"]
        if lg["send"] and lg["channel"]:
            key = (guild.id, section, event, uid)
            now = time.monotonic()
            if event == "violation" and now - self.throttle.get(key, 0) < 20:
                return lid
            self.throttle[key] = now
            ch = guild.get_channel(lg["channel"])
            if isinstance(ch, discord.TextChannel):
                e = discord.Embed(title=f"{SECLABEL.get(section, section)} • {EVLABEL.get(event, event)}",
                                  color=COLORS.get(section, 0x95A5A6), timestamp=discord.utils.utcnow())
                if uid:
                    e.add_field(name="العضو" if section != "settings" else "بواسطة",
                                value=f"<@{uid}> (`{uid}`)")
                if action:
                    e.add_field(name="الإجراء", value=str(action)[:300])
                if reason:
                    e.add_field(name="السبب", value=str(reason)[:300], inline=False)
                if detail:
                    e.add_field(name="تفاصيل", value=str(detail)[:900], inline=False)
                e.set_footer(text=f"#{lid}")
                try:
                    await ch.send(embed=e, allowed_mentions=NOMENT)
                except discord.HTTPException:
                    pass
        return lid

    async def query_logs(self, gid, section="", q="", before=0, limit=25):
        sql, args = "SELECT * FROM prot_logs WHERE guild_id = ?", [gid]
        if section:
            sql += " AND section = ?"
            args.append(section)
        if q:
            like = "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
            sql += (" AND (actor_name LIKE ? ESCAPE '\\' OR reason LIKE ? ESCAPE '\\' OR detail LIKE ? "
                    "ESCAPE '\\' OR action LIKE ? ESCAPE '\\'")
            args += [like] * 4
            if q.isdigit():
                sql += " OR actor_id = ?"
                args.append(int(q))
            sql += ")"
        if before:
            sql += " AND id < ?"
            args.append(before)
        sql += " ORDER BY id DESC LIMIT ?"
        args.append(limit + 1)
        cur = await self.bot.db.conn.execute(sql, args)
        rows = [dict(r) for r in await cur.fetchall()]
        more = len(rows) > limit
        items = [{"id": r["id"], "ts": r["ts"], "section": r["section"], "event": r["event"],
                  "evl": EVLABEL.get(r["event"], r["event"]), "uid": str(r["actor_id"] or ""),
                  "uname": r["actor_name"] or "", "action": r["action"] or "", "reason": r["reason"] or "",
                  "detail": r["detail"] or "", "undoable": bool(r["undo"]) and not r["undone"],
                  "undone": bool(r["undone"])} for r in rows[:limit]]
        return items, more

    async def undo_log(self, guild, lid, who):
        cur = await self.bot.db.conn.execute(
            "SELECT * FROM prot_logs WHERE id = ? AND guild_id = ?", (lid, guild.id))
        row = await cur.fetchone()
        if not row or not row["undo"]:
            return "هذا الإجراء ما يقبل التراجع."
        if row["undone"]:
            return "تم التراجع عنه من قبل."
        u = json.loads(row["undo"])
        reason = f"تراجع من اللوحة: {who[1]}"
        try:
            if u["type"] == "timeout":
                m = await self.member_of(guild, u["user"])
                if m is None:
                    return "العضو مو موجود في السيرفر."
                await m.timeout(None, reason=reason)
            elif u["type"] == "ban":
                await guild.unban(discord.Object(id=u["user"]), reason=reason)
            elif u["type"] == "roles":
                m = await self.member_of(guild, u["user"])
                if m is None:
                    return "العضو مو موجود في السيرفر."
                roles = [guild.get_role(i) for i in u["roles"]]
                roles = [r for r in roles if r and not r.managed and r < guild.me.top_role]
                if not roles:
                    return "الرتب انحذفت أو صارت أعلى من رتبة البوت."
                await m.add_roles(*roles, reason=reason)
        except discord.NotFound:
            return "ما عاد موجود (ممكن انفك من قبل)."
        except discord.Forbidden:
            return "ما عندي صلاحية للتراجع."
        except discord.HTTPException:
            return "فشل التراجع، جرب بعد شوي."
        await self.bot.db.conn.execute("UPDATE prot_logs SET undone = 1 WHERE id = ?", (lid,))
        await self.bot.db.conn.commit()
        await self.add_log(guild, row["section"], "undo", who, "تراجع", f"تراجع عن #{lid}",
                           f"{row['action'] or ''}")
        return None

    # ---------- الطوارئ ----------
    @staticmethod
    def pv(x):
        return -1 if x is None else (1 if x else 0)

    @staticmethod
    def unpv(n):
        return None if n == -1 else bool(n)

    async def set_status(self, gid, text):
        await self.bot.db.conn.execute(
            "INSERT INTO prot_state (guild_id, status) VALUES (?, ?) "
            "ON CONFLICT(guild_id) DO UPDATE SET status = excluded.status", (gid, text))
        await self.bot.db.conn.commit()

    async def set_emergency(self, guild, on: bool, who) -> str:
        gid = guild.id
        if bool(self.emerg.get(gid)) == on:
            return "الحالة هي نفسها."
        c = await self.cfg(gid)
        await self.bot.db.conn.execute(
            "INSERT INTO prot_state (guild_id, active, since, by_name, status) VALUES (?, ?, ?, ?, ?) "
            "ON CONFLICT(guild_id) DO UPDATE SET active = excluded.active, since = excluded.since, "
            "by_name = excluded.by_name, status = excluded.status",
            (gid, int(on), time.time(), who[1], "جاري التنفيذ..."))
        await self.bot.db.conn.commit()
        self.emerg[gid] = on
        await self.add_log(guild, "emergency", "on" if on else "off", who,
                           "تفعيل وضع الطوارئ" if on else "إيقاف وضع الطوارئ", "")
        self.spawn(self._engage(guild, c, who) if on else self._release(guild, c, who))
        return "تم التفعيل، جاري تنفيذ الإجراءات..." if on else "تم الإيقاف، جاري إرجاع الصلاحيات..."

    async def announce(self, guild, c, title, text, color):
        lg = c["logs"]
        ch = guild.get_channel(lg["channel"]) if lg["channel"] else None
        if c["emergency"]["announce"] and isinstance(ch, discord.TextChannel):
            try:
                await ch.send(embed=discord.Embed(title=title, description=text, color=color,
                                                  timestamp=discord.utils.utcnow()))
            except discord.HTTPException:
                pass

    async def _engage(self, guild, c, who):
        e, gid, notes, locked = c["emergency"], guild.id, [], 0
        try:
            if e["invites"]:
                try:
                    await guild.edit(invites_disabled=True, reason="وضع الطوارئ")
                    await self.bot.db.conn.execute("UPDATE prot_state SET paused = 1 WHERE guild_id = ?", (gid,))
                    await self.bot.db.conn.commit()
                    notes.append("الدعوات متوقفة")
                except (TypeError, discord.HTTPException):
                    notes.append("تعذر إيقاف الدعوات")
            if e["lock"]:
                everyone = guild.default_role
                talk = [r for r in (guild.get_role(i) for i in e["talk_roles"]) if r]
                chans = [ch for ch in guild.text_channels
                         if ch.id not in e["keep_open"] and ch.category_id not in e["keep_open"]]
                for n, ch in enumerate(chans, 1):
                    if not self.emerg.get(gid):
                        break
                    if not ch.permissions_for(everyone).view_channel:
                        continue
                    ow = ch.overwrites_for(everyone)
                    if ow.send_messages is False:
                        continue
                    data = {"e": [self.pv(ow.send_messages), self.pv(ow.send_messages_in_threads)], "r": {}}
                    for r in talk:
                        ro = ch.overwrites_for(r)
                        data["r"][str(r.id)] = [self.pv(ro.send_messages), self.pv(ro.send_messages_in_threads)]
                    await self.bot.db.conn.execute(
                        "INSERT OR REPLACE INTO prot_lock (guild_id, channel_id, data) VALUES (?, ?, ?)",
                        (gid, ch.id, json.dumps(data)))
                    await self.bot.db.conn.commit()
                    try:
                        await ch.set_permissions(everyone, send_messages=False,
                                                 send_messages_in_threads=False, reason="وضع الطوارئ")
                        for r in talk:
                            await ch.set_permissions(r, send_messages=True,
                                                     send_messages_in_threads=True, reason="وضع الطوارئ")
                        locked += 1
                    except discord.HTTPException:
                        await self.bot.db.conn.execute(
                            "DELETE FROM prot_lock WHERE guild_id = ? AND channel_id = ?", (gid, ch.id))
                        await self.bot.db.conn.commit()
                    if n % 5 == 0:
                        await self.set_status(gid, f"جاري القفل {n}/{len(chans)}")
                    await asyncio.sleep(0.4)
                notes.append(f"قُفل {locked} روم")
            await self.set_status(gid, " • ".join(notes) or "تم")
            await self.announce(guild, c, "🆘 وضع الطوارئ مفعّل",
                                f"فعّله: {who[1]}\n" + "\n".join(f"• {x}" for x in notes), 0xE91E63)
        except Exception:
            log.exception("فشل تفعيل الطوارئ")
            await self.set_status(gid, "صار خطأ أثناء التفعيل")
        if not self.emerg.get(gid):
            await self._release(guild, c, who, quiet=True)

    async def _restore(self, ch, target, prev):
        ow = ch.overwrites_for(target)
        ow.send_messages, ow.send_messages_in_threads = self.unpv(prev[0]), self.unpv(prev[1])
        await ch.set_permissions(target, overwrite=None if ow.is_empty() else ow, reason="انتهاء الطوارئ")

    async def _release(self, guild, c, who, quiet=False):
        gid = guild.id
        try:
            cur = await self.bot.db.conn.execute(
                "SELECT channel_id, data FROM prot_lock WHERE guild_id = ?", (gid,))
            rows = await cur.fetchall()
            for row in rows:
                ch = guild.get_channel(row["channel_id"])
                if ch is not None:
                    data = json.loads(row["data"])
                    try:
                        await self._restore(ch, guild.default_role, data["e"])
                        for rid, prev in data["r"].items():
                            r = guild.get_role(int(rid))
                            if r:
                                await self._restore(ch, r, prev)
                    except discord.HTTPException:
                        pass
                    await asyncio.sleep(0.4)
                await self.bot.db.conn.execute(
                    "DELETE FROM prot_lock WHERE guild_id = ? AND channel_id = ?", (gid, row["channel_id"]))
                await self.bot.db.conn.commit()
            cur = await self.bot.db.conn.execute("SELECT paused FROM prot_state WHERE guild_id = ?", (gid,))
            st = await cur.fetchone()
            if st and st["paused"]:
                try:
                    await guild.edit(invites_disabled=False, reason="انتهاء الطوارئ")
                except (TypeError, discord.HTTPException):
                    pass
                await self.bot.db.conn.execute("UPDATE prot_state SET paused = 0 WHERE guild_id = ?", (gid,))
                await self.bot.db.conn.commit()
            await self.set_status(gid, "الوضع طبيعي")
            if not quiet:
                await self.announce(guild, c, "✅ انتهى وضع الطوارئ",
                                    f"أوقفه: {who[1]}\nتم إرجاع صلاحيات الرومات.", 0x2ECC71)
        except Exception:
            log.exception("فشل إيقاف الطوارئ")
            await self.set_status(gid, "صار خطأ أثناء الإيقاف")

    async def status(self, guild) -> dict:
        db, gid = self.bot.db.conn, guild.id
        cur = await db.execute("SELECT * FROM prot_state WHERE guild_id = ?", (gid,))
        st = await cur.fetchone()
        cur = await db.execute("SELECT COUNT(*) FROM prot_lock WHERE guild_id = ?", (gid,))
        locked = (await cur.fetchone())[0]
        cur = await db.execute(
            "SELECT COUNT(*) FROM prot_logs WHERE guild_id = ? AND ts > ? AND section IN "
            "('spam','raid','links','words','nuke')", (gid, time.time() - 3600))
        events = (await cur.fetchone())[0]
        now = discord.utils.utcnow()
        return {"active": bool(self.emerg.get(gid)), "since": st["since"] if st else None,
                "by": (st["by_name"] if st else "") or "", "status": (st["status"] if st else "") or "",
                "locked": locked, "members": guild.member_count or 0,
                "joins_hour": sum(1 for m in guild.members
                                  if m.joined_at and (now - m.joined_at).total_seconds() < 3600),
                "timed_out": sum(1 for m in guild.members if m.is_timed_out()), "events_hour": events}

    # ---------- تنظيف دوري ----------
    @tasks.loop(minutes=10)
    async def housekeeping(self):
        try:
            now = time.monotonic()
            for d, f in ((self.msgs, lambda q: not q or now - q[-1][0] > 300),
                         (self.strikes, lambda v: not v or now - v[-1] > 3600),
                         (self.nuke, lambda q: not q or now - q[-1] > 600)):
                for k in [k for k, v in d.items() if f(v)]:
                    del d[k]
            if len(self.warned) > 1000:
                self.warned.clear()
            if len(self.throttle) > 1000:
                self.throttle.clear()
            self.tick += 1
            if self.tick % 6 == 1:
                for g in self.bot.guilds:
                    keep = (await self.cfg(g.id))["logs"]["keep_days"]
                    await self.bot.db.conn.execute(
                        "DELETE FROM prot_logs WHERE guild_id = ? AND ts < ?",
                        (g.id, time.time() - keep * 86400))
                await self.bot.db.conn.commit()
        except Exception:
            log.exception("خطأ في التنظيف الدوري")

    @housekeeping.before_loop
    async def _hk_wait(self):
        await self.bot.wait_until_ready()


async def setup(bot: commands.Bot):
    await bot.add_cog(Protection(bot))


# ====================== صفحات لوحة التحكم ======================
PCSS = """
.fl{margin-bottom:10px}
.sw{display:flex;align-items:center;justify-content:space-between;gap:12px;margin:0;padding:12px 0;border-top:1px solid #c8a45d1f;color:#f3ead7;font-size:15px;cursor:pointer}
.sw input{display:none}
.sw i{width:46px;height:26px;border-radius:30px;background:#3a1a1f;position:relative;flex:none;transition:.2s}
.sw i:after{content:"";position:absolute;top:3px;right:3px;width:20px;height:20px;border-radius:50%;background:#e8cf9a;transition:.2s}
.sw input:checked + i{background:#a30d26}
.sw input:checked + i:after{right:23px}
.pgrid{display:grid;grid-template-columns:1fr 1fr;gap:12px;margin-bottom:14px}
.pc{display:flex;flex-direction:column;align-items:center;text-align:center;gap:6px;margin:0}
.pc .ic{font-size:34px}.pc h3{margin:0;font-size:16px}
.pc p{margin:0;font-size:12px;color:#b8a98e;min-height:34px}
.pill{font-size:12px;padding:3px 10px;border-radius:20px;border:1px solid #c8a45d55;color:#b8a98e}
.pill.on{background:#12351f;border-color:#2c6b45;color:#9be8b3}
.pill.bad{background:#2a0508;border-color:#a30d26;color:#ffb3b3}
.mast{display:flex;align-items:center;justify-content:space-between;gap:12px}
.ck{display:flex;justify-content:space-between;gap:10px;padding:8px 0;border-top:1px solid #c8a45d1f;font-size:14px}
.ck:first-child{border-top:0}
.ev{padding:10px 0;border-top:1px solid #c8a45d1f;font-size:14px}
.ev:first-child{border-top:0}
.evh{display:flex;justify-content:space-between;gap:8px;font-weight:700}
.evh small{color:#b8a98e;font-weight:400}
.evb{color:#d9c28f;font-size:13px;margin-top:4px;line-height:1.8;word-break:break-word;white-space:pre-wrap}
.fil{display:flex;gap:8px;flex-wrap:wrap;margin:10px 0}
.big{font-size:18px;padding:16px}
.btn.danger{background:linear-gradient(110deg,#b3121b,#6a0a10)}
.stg{display:grid;grid-template-columns:1fr 1fr;gap:10px;margin:12px 0}
.stg div{background:#0006;border:1px solid #c8a45d33;border-radius:14px;padding:10px;text-align:center}
.stg b{display:block;font-size:20px;color:#e8cf9a}.stg span{font-size:12px;color:#b8a98e}
.savebar{position:sticky;bottom:12px;z-index:20;background:#080808cc;backdrop-filter:blur(8px);padding:8px;border-radius:16px;border:1px solid #c8a45d33;margin:14px 0}
details summary{cursor:pointer;font-weight:800;color:#e8cf9a}
"""

PAGE = r"""
<div class="row"><h1>__ICON__ __TITLE__</h1><a class="btn alt sm" href="/g/__GID__/protection">رجوع</a></div>
<p class="muted">__DESC__</p>
<div id="top"></div>
<div id="form"></div>
<div class="savebar"><button class="btn wide" id="save" type="button">💾 حفظ</button></div>
<div id="extra"></div>
<div class="toast" id="toast"></div>
<script>
(function(){
var S=__INIT__,V=S.values,B='/api/'+S.gid+'/protection/',tt,qt;
var SECS={spam:['💬','السبام'],raid:['🚨','الريد'],links:['🔗','الروابط'],words:['🚫','الكلمات'],nuke:['🏰','حماية السيرفر'],emergency:['🆘','الطوارئ'],settings:['⚙️','الإعدادات']};
function $(i){return document.getElementById(i)}
function el(t,c,x){var n=document.createElement(t);if(c)n.className=c;if(x!==undefined)n.textContent=x;return n}
function toast(t){var b=$('toast');b.textContent=t;b.classList.add('on');clearTimeout(tt);tt=setTimeout(function(){b.classList.remove('on')},3000)}
function api(m,u,b){var o={method:m,credentials:'same-origin',headers:{'X-CSRF':S.csrf}};
 if(b!==undefined){o.headers['Content-Type']='application/json';o.body=JSON.stringify(b)}
 return fetch(u,o).then(function(r){return r.json()}).catch(function(){return {ok:false,error:'تعذر الاتصال بالسيرفر.'}})}
function opt(s,v,t){var o=document.createElement('option');o.value=v;o.textContent=t;s.appendChild(o)}
function chips(list,key){var c=el('div','chips');
 list.forEach(function(r){var l=el('label','chipc'),cb=document.createElement('input');cb.type='checkbox';cb.checked=V[key].indexOf(r.id)>-1;
  cb.onchange=function(){var x=V[key].indexOf(r.id);if(this.checked&&x<0)V[key].push(r.id);if(!this.checked&&x>-1)V[key].splice(x,1)};
  l.appendChild(cb);l.appendChild(el('span','',r.name));c.appendChild(l)});
 if(!list.length)c.appendChild(el('span','muted','ما فيه خيارات'));return c}
function ctl(f){
 var k=f.k,t=f.t,box=el('div','fl'),i;
 if(t==='toggle'){var l=el('label','sw');l.appendChild(el('span','',f.label));i=document.createElement('input');i.type='checkbox';i.checked=!!V[k];
  i.onchange=function(){V[k]=this.checked};l.appendChild(i);l.appendChild(document.createElement('i'));box.appendChild(l);return box}
 box.appendChild(el('label','',f.label));
 if(f.hint)box.appendChild(el('div','muted',f.hint));
 if(t==='number'){i=document.createElement('input');i.type='number';i.min=f.min;i.max=f.max;i.value=V[k];i.oninput=function(){V[k]=this.value};box.appendChild(i)}
 else if(t==='text'){i=document.createElement('input');i.maxLength=f.max||200;i.value=V[k];i.oninput=function(){V[k]=this.value};box.appendChild(i)}
 else if(t==='textarea'||t==='ids'){i=document.createElement('textarea');i.rows=4;i.value=V[k];i.oninput=function(){V[k]=this.value};box.appendChild(i)}
 else if(t==='select'){i=document.createElement('select');f.opts.forEach(function(o){opt(i,o[0],o[1])});i.value=V[k];i.onchange=function(){V[k]=this.value};box.appendChild(i)}
 else if(t==='channel'){i=document.createElement('select');opt(i,'0','— بدون —');S.channels.forEach(function(x){opt(i,x.id,x.name)});
  i.value=V[k];if(i.value!==V[k])i.value='0';i.onchange=function(){V[k]=this.value};box.appendChild(i)}
 else if(t==='channels'){box.appendChild(chips(S.chans_multi,k))}
 else if(t==='roles'){box.appendChild(chips(S.roles,k))}
 return box}
S.groups.forEach(function(g){var c=el('div','card');c.appendChild(el('h3','',g.title));g.fields.forEach(function(f){c.appendChild(ctl(f))});$('form').appendChild(c)});
$('save').onclick=function(){var b=this;b.disabled=true;
 api('POST',B+'save/'+S.sec,V).then(function(r){b.disabled=false;toast(r.ok?'✅ تم الحفظ':(r.error||'صار خطأ'))})};

/* ---------- عارض السجلات ---------- */
function logsUI(){
 var card=el('div','card'),cur='',before=0;
 card.appendChild(el('h3','','📜 سجل الأحداث'));
 var fil=el('div','fil'),list=el('div',''),more=el('button','btn alt wide','تحميل المزيد');more.type='button';more.style.display='none';more.style.marginTop='10px';
 var items=[['','الكل']].concat(Object.keys(SECS).map(function(k){return [k,SECS[k][0]+' '+SECS[k][1]]}));
 items.forEach(function(p,ix){var b=el('button','stb'+(ix===0?' on':''),p[1]);b.type='button';
  b.onclick=function(){cur=p[0];[].forEach.call(fil.children,function(x){x.classList.remove('on')});b.classList.add('on');load(true)};fil.appendChild(b)});
 var q=document.createElement('input');q.placeholder='🔎 ابحث بآيدي العضو أو كلمة (سبب، إجراء، اسم)';
 q.oninput=function(){clearTimeout(qt);qt=setTimeout(function(){load(true)},350)};
 card.appendChild(fil);card.appendChild(q);card.appendChild(list);card.appendChild(more);$('extra').appendChild(card);
 function row(x){
  var d=el('div','ev'),h=el('div','evh'),s=SECS[x.section]||['•',x.section];
  h.appendChild(el('span','',s[0]+' '+x.evl));h.appendChild(el('small','',new Date(x.ts*1000).toLocaleString('ar')));d.appendChild(h);
  var lines=[];
  if(x.uname||x.uid)lines.push((x.section==='settings'||x.event==='undo'?'بواسطة: ':'العضو: ')+x.uname+(x.uid?' ('+x.uid+')':''));
  if(x.action)lines.push('الإجراء: '+x.action);
  if(x.reason)lines.push('السبب: '+x.reason);
  if(x.detail)lines.push(x.detail);
  d.appendChild(el('div','evb',lines.join('\n')));
  if(x.undone)d.appendChild(el('span','pill','↩️ تم التراجع'));
  else if(x.undoable){var u=el('button','btn alt sm','↩️ تراجع');u.type='button';u.style.marginTop='8px';var armed=false;
   u.onclick=function(){if(!armed){armed=true;u.textContent='⚠️ اضغط مرة ثانية للتأكيد';setTimeout(function(){armed=false;u.textContent='↩️ تراجع'},4000);return}
    u.disabled=true;api('POST',B+'undo',{id:x.id}).then(function(r){toast(r.ok?'✅ تم التراجع':(r.error||'صار خطأ'));if(r.ok)load(true);else u.disabled=false})};
   d.appendChild(u)}
  return d}
 function load(reset){
  if(reset){before=0;list.textContent=''}
  api('GET',B+'logs?section='+encodeURIComponent(cur)+'&q='+encodeURIComponent(q.value.trim())+'&before='+before).then(function(r){
   if(!r.ok){toast(r.error||'صار خطأ');return}
   r.items.forEach(function(x){list.appendChild(row(x));before=x.id});
   if(!r.items.length&&reset)list.appendChild(el('div','muted','ما فيه أحداث.'));
   more.style.display=r.more?'block':'none'})}
 more.onclick=function(){load(false)};
 load(true)}

/* ---------- مركز الطوارئ ---------- */
function emUI(){
 var card=el('div','card');card.appendChild(el('h3','','🆘 حالة السيرفر'));
 var pill=el('span','pill'),line=el('div','muted'),grid=el('div','stg'),btn=el('button','btn wide big',''),cf=el('div','');btn.type='button';cf.style.display='none';
 card.appendChild(pill);card.appendChild(line);card.appendChild(grid);card.appendChild(btn);card.appendChild(cf);$('top').appendChild(card);
 var active=false;
 function stat(b,s){var d=document.createElement('div');d.appendChild(el('b','',String(b)));d.appendChild(el('span','',s));grid.appendChild(d)}
 function draw(r){active=r.active;
  pill.className='pill '+(r.active?'bad':'on');
  pill.textContent=r.active?('🆘 الطوارئ فعّال'+(r.since?' منذ '+new Date(r.since*1000).toLocaleString('ar'):'')+(r.by?' • '+r.by:'')):'✅ الوضع طبيعي';
  line.textContent=r.status||'';grid.textContent='';
  stat(r.members,'👥 الأعضاء');stat(r.joins_hour,'📥 دخلوا آخر ساعة');stat(r.locked,'🔒 رومات مقفلة');stat(r.timed_out,'🔇 كتم فعّال');stat(r.events_hour,'🛡️ أحداث آخر ساعة');
  btn.textContent=r.active?'✅ إيقاف وضع الطوارئ':'🆘 تفعيل وضع الطوارئ';btn.className='btn wide big'+(r.active?'':' danger')}
 function load(){api('GET',B+'status').then(function(r){if(r.ok)draw(r.s)})}
 btn.onclick=function(){cf.textContent='';cf.style.display='block';cf.style.marginTop='10px';
  cf.appendChild(el('div','muted',active?'متأكد تبي توقف الطوارئ؟ ترجع صلاحيات الرومات زي ما كانت.':'متأكد؟ بينقفل السيرفر حسب إعداداتك تحت ويتشدد الفحص.'));
  var ok=el('button','btn wide','تأكيد');ok.type='button';ok.style.marginTop='8px';
  var no=el('button','btn alt wide','إلغاء');no.type='button';no.style.marginTop='8px';no.onclick=function(){cf.style.display='none'};
  ok.onclick=function(){ok.disabled=true;api('POST',B+'emergency',{on:!active}).then(function(r){cf.style.display='none';toast(r.ok?r.message:(r.error||'صار خطأ'));load()})};
  cf.appendChild(ok);cf.appendChild(no)};
 setInterval(load,10000);load()}
if(S.sec==='logs')logsUI();
if(S.sec==='emergency')emUI();
})();
</script>
"""

HOME_JS = r"""<script>(function(){
var S=__P__,b=document.getElementById('mt'),t=document.getElementById('mst');
function draw(){t.className='pill '+(S.on?'on':'bad');t.textContent=S.on?'✅ الحماية العامة مفعّلة':'⏸️ الحماية العامة متوقفة';b.textContent=S.on?'إيقاف الحماية':'تشغيل الحماية'}
b.onclick=function(){b.disabled=true;
 fetch('/api/'+S.gid+'/protection/master',{method:'POST',credentials:'same-origin',headers:{'X-CSRF':S.csrf,'Content-Type':'application/json'},body:JSON.stringify({on:!S.on})})
 .then(function(r){return r.json()}).then(function(r){b.disabled=false;if(r.ok){S.on=r.on;draw()}else alert(r.error||'صار خطأ')})
 .catch(function(){b.disabled=false;alert('تعذر الاتصال')})};
draw()})();</script>"""

CARD_DESC = "سبام وريد وروابط وكلمات وحماية للسيرفر"


def add_section_card(D):
    """يضيف بطاقة «الحماية» جنب التكتات في صفحة أقسام السيرفر بدون تعديل dashboard.py"""
    if hasattr(D, "register_section"):
        D.register_section("protection", 2, "🛡️", "الحماية", CARD_DESC, "/g/{gid}/protection")
        return
    if getattr(D.app_page, "_prot", False):
        return
    orig = D.app_page

    def patched(sess, title, body, status=200):
        gid = sess.get("gid")
        tail = "</div></div>"
        if (gid and '<div class="secs">' in body and 'class="sh">الأقسام' in body
                and "/protection" not in body and body.rstrip().endswith(tail)):
            card = (f'<div class="card sec"><div class="ic">🛡️</div><h3>الحماية</h3><p>{CARD_DESC}</p>'
                    f'<a class="btn sm" href="/g/{gid}/protection">تعديل</a></div>')
            body = body.rstrip()[:-6] + card + "</div>"
        return orig(sess, title, body, status)

    patched._prot = True
    D.app_page = patched


def register_web(app, cog):
    import dashboard as D
    from fastapi import Request
    from fastapi.responses import JSONResponse, RedirectResponse

    bot, e, jerr = cog.bot, D.e, D.jerr
    add_section_card(D)

    async def is_admin(sess, guild) -> bool:
        if sess["uid"] == guild.owner_id:
            return True
        m = await cog.member_of(guild, sess["uid"])
        return bool(m and m.guild_permissions.administrator)

    async def pguard(request: Request, gid: int):
        sess = D.get_session(request)
        if not sess:
            return None, None, RedirectResponse("/")
        guild = bot.get_guild(gid)
        back = f'<a class="btn" href="/g/{gid}">رجوع</a>'
        if guild is None or str(gid) not in sess["guilds"]:
            return sess, None, D.app_page(sess, "ممنوع", '<div class="card err">ما عندك صلاحية على هذا السيرفر.</div>' + back, 403)
        if not await is_admin(sess, guild):
            return sess, None, D.app_page(sess, "ممنوع", '<div class="card err">قسم الحماية لأصحاب صلاحية Administrator فقط.</div>' + back, 403)
        if sess.get("gid") != gid:
            sess["gid"] = gid
            D.remember(request, sess)
        return sess, guild, None

    async def jguard(request: Request, gid: int, write: bool):
        sess = D.get_session(request)
        if not sess:
            return None, None, jerr("انتهت الجلسة، سجّل دخول من جديد.", 401)
        guild = bot.get_guild(gid)
        if guild is None or str(gid) not in sess["guilds"] or not await is_admin(sess, guild):
            return None, None, jerr("قسم الحماية لأصحاب صلاحية Administrator فقط.", 403)
        if write and not D.csrf_ok(sess, request.headers.get("x-csrf", "")):
            return None, None, jerr("انتهت الجلسة، حدّث الصفحة.", 403)
        return sess, guild, None

    def who(sess):
        return (sess["uid"], sess["user"])

    # ---------- الصفحة الرئيسية للحماية ----------
    @app.get("/g/{gid}/protection")
    async def p_home(request: Request, gid: int):
        sess, guild, deny = await pguard(request, gid)
        if deny:
            return deny
        c = await cog.cfg(gid)
        p = guild.me.guild_permissions
        checks = [("حذف الرسائل", p.manage_messages), ("كتم الأعضاء", p.moderate_members),
                  ("طرد الأعضاء", p.kick_members), ("حظر الأعضاء", p.ban_members),
                  ("إدارة الرتب", p.manage_roles), ("قراءة سجل التدقيق", p.view_audit_log),
                  ("إدارة الرومات (للطوارئ)", p.manage_channels), ("إدارة السيرفر (إيقاف الدعوات)", p.manage_guild),
                  ("قراءة محتوى الرسائل", bot.intents.message_content),
                  ("متابعة الأعضاء", bot.intents.members)]
        ready = all(ok or p.administrator for _, ok in checks[:8]) and all(ok for _, ok in checks[8:])
        rows = "".join(f'<div class="ck"><span>{n}</span><span>{"✅" if (ok or (i < 8 and p.administrator)) else "❌"}</span></div>'
                       for i, (n, ok) in enumerate(checks))
        above = sum(1 for r in guild.roles if r.position > guild.me.top_role.position)
        rows += (f'<div class="ck"><span>رتب أعلى من رتبة البوت</span><span>{above}</span></div>'
                 '<div class="muted" style="margin-top:6px">ارفع رتبة البوت فوق الرتب اللي تبي يتحكم فيها.</div>')
        cards = ""
        for key, icon, title, desc in SEC_META:
            if key in ("spam", "raid", "links", "words", "nuke", "logs"):
                pill = ('<span class="pill on">✅ مفعّل</span>' if c[key]["enabled"]
                        else '<span class="pill">⚪ متوقف</span>')
            elif key == "exempt":
                ex = c["exempt"]
                pill = f'<span class="pill">{len(ex["roles"]) + len(ex["users"]) + len(ex["channels"])} استثناء</span>'
            else:
                pill = ('<span class="pill bad">🆘 فعّال</span>' if cog.emerg.get(gid)
                        else '<span class="pill">جاهز</span>')
            cards += (f'<div class="card pc"><div class="ic">{icon}</div><h3>{title}</h3><p>{desc}</p>{pill}'
                      f'<a class="btn sm" href="/g/{gid}/protection/{key}">إدارة</a></div>')
        items, _ = await cog.query_logs(gid, limit=5)
        evs = "".join(
            f'<div class="ev"><div class="evh"><span>{e(SECLABEL.get(x["section"], x["section"]))} • {e(x["evl"])}</span>'
            f'<small>{e(datetime.fromtimestamp(x["ts"]).strftime("%m-%d %H:%M"))}</small></div>'
            f'<div class="evb">{e(x["uname"])} — {e(x["action"] or x["reason"])}</div></div>' for x in items
        ) or '<div class="muted">ما فيه أحداث للحين.</div>'
        init = {"gid": str(gid), "csrf": sess["csrf"], "on": c["master"]}
        body = (f"<style>{PCSS}</style>"
                f'<div class="row"><h1>🛡️ الحماية</h1><a class="btn alt sm" href="/g/{gid}">رجوع</a></div>'
                f'<div class="card mast"><div><b>الحماية العامة</b><div class="muted">إيقافها يوقف كل الأقسام</div>'
                f'<span id="mst" class="pill"></span></div><button class="btn sm" id="mt" type="button"></button></div>'
                f'<details class="card"><summary>{"✅ البوت جاهز" if ready else "⚠️ فيه نواقص في الجاهزية"}</summary>{rows}</details>'
                f'<div class="pgrid">{cards}</div>'
                f'<div class="card"><h3>آخر الأحداث الأمنية</h3>{evs}'
                f'<a class="btn alt sm wide" style="margin-top:10px" href="/g/{gid}/protection/logs">كل السجلات</a></div>'
                + HOME_JS.replace("__P__", D.json_for_script(init)))
        return D.app_page(sess, "الحماية", body)

    # ---------- صفحة قسم ----------
    @app.get("/g/{gid}/protection/{sec}")
    async def p_sec(request: Request, gid: int, sec: str):
        if sec not in ORDER:
            return RedirectResponse(f"/g/{gid}/protection")
        sess, guild, deny = await pguard(request, gid)
        if deny:
            return deny
        c = await cog.cfg(gid)
        meta = next(m for m in SEC_META if m[0] == sec)
        text_ch = [{"id": str(ch.id), "name": f"# {ch.name}"} for ch in guild.text_channels][:100]
        init = {
            "gid": str(gid), "csrf": sess["csrf"], "sec": sec, "values": to_client(sec, c[sec]),
            "groups": [{"title": g["title"], "fields": [{k: v for k, v in f.items() if k != "d"} for f in g["fields"]]}
                       for g in SCHEMA[sec]],
            "channels": text_ch,
            "chans_multi": text_ch + [{"id": str(ch.id), "name": f"📁 {ch.name}"} for ch in guild.categories][:50],
            "roles": [{"id": str(r.id), "name": r.name} for r in reversed(guild.roles)
                      if not r.is_default() and not r.managed][:100],
        }
        body = (f"<style>{PCSS}</style>" + PAGE.replace("__ICON__", meta[1]).replace("__TITLE__", e(meta[2]))
                .replace("__GID__", str(gid)).replace("__DESC__", e(meta[3]))
                .replace("__INIT__", D.json_for_script(init)))
        return D.app_page(sess, meta[2], body)

    # ---------- واجهات JSON ----------
    @app.post("/api/{gid}/protection/master")
    async def p_master(request: Request, gid: int):
        sess, guild, deny = await jguard(request, gid, True)
        if deny:
            return deny
        d = await D.read_json(request) or {}
        c = await cog.cfg(gid)
        c["master"] = bool(d.get("on"))
        await cog.save_cfg(gid, c)
        await cog.add_log(guild, "settings", "settings", who(sess),
                          "تشغيل الحماية العامة" if c["master"] else "إيقاف الحماية العامة", "")
        return JSONResponse({"ok": True, "on": c["master"]})

    @app.post("/api/{gid}/protection/save/{sec}")
    async def p_save(request: Request, gid: int, sec: str):
        sess, guild, deny = await jguard(request, gid, True)
        if deny:
            return deny
        d = await D.read_json(request)
        if d is None or sec not in ORDER:
            return jerr("بيانات غير صحيحة.")
        c = await cog.cfg(gid)
        new = clean_sec(sec, d, c[sec], guild)
        changes = diff(sec, c[sec], new)
        c[sec] = new
        await cog.save_cfg(gid, c)
        if changes and (c["logs"]["settings_log"] or sec == "logs"):
            title = next(m[2] for m in SEC_META if m[0] == sec)
            await cog.add_log(guild, "settings", "settings", who(sess), f"عدّل قسم {title}", "", changes)
        return JSONResponse({"ok": True})

    @app.get("/api/{gid}/protection/logs")
    async def p_logs(request: Request, gid: int, section: str = "", q: str = "", before: int = 0):
        sess, guild, deny = await jguard(request, gid, False)
        if deny:
            return deny
        if section and section not in SECLABEL:
            section = ""
        items, more = await cog.query_logs(gid, section, q.strip()[:60], max(before, 0))
        return JSONResponse({"ok": True, "items": items, "more": more})

    @app.post("/api/{gid}/protection/undo")
    async def p_undo(request: Request, gid: int):
        sess, guild, deny = await jguard(request, gid, True)
        if deny:
            return deny
        d = await D.read_json(request) or {}
        err = await cog.undo_log(guild, _i(d.get("id")), who(sess))
        return jerr(err) if err else JSONResponse({"ok": True})

    @app.get("/api/{gid}/protection/status")
    async def p_status(request: Request, gid: int):
        sess, guild, deny = await jguard(request, gid, False)
        if deny:
            return deny
        return JSONResponse({"ok": True, "s": await cog.status(guild)})

    @app.post("/api/{gid}/protection/emergency")
    async def p_emergency(request: Request, gid: int):
        sess, guild, deny = await jguard(request, gid, True)
        if deny:
            return deny
        d = await D.read_json(request) or {}
        msg = await cog.set_emergency(guild, bool(d.get("on")), who(sess))
        return JSONResponse({"ok": True, "message": msg})
