"""تعريف أقسام اللوحة وحفظ إعداداتها (يستخدمه الداشبورد والكوجات)."""
import json
import re
import time

HEX = re.compile(r"#[0-9a-fA-F]{6}")
IMG = re.compile(r"https://\S{1,480}|/uploads/[a-f0-9]{32}\.(?:png|jpg|gif|webp)")


def F(k, t, label, d, **kw):
    return {"k": k, "t": t, "label": label, "d": d, **kw}


PUNISH = [["none", "بدون (حذف الرسالة فقط)"], ["timeout", "كتم مؤقت"], ["kick", "طرد"]]
ACTIONS = [["kick", "طرد"], ["ban", "حظر"], ["timeout", "كتم ساعة"]]


def wl(kind):
    w = kind == "welcome"
    return [
        {"title": "الإعدادات", "fields": [
            F("enabled", "toggle", "تفعيل الترحيب" if w else "تفعيل المغادرة", False),
            F("channel", "channel", "الروم", 0),
            F("message", "textarea", "الرسالة (فوق البانل، اختيارية)",
              "يا هلا ومرحبا {user} في {server} 🌹" if w else "",
              hint="المتغيرات: {user} {name} {server} {number} {count}", max=1500)]},
        {"title": "البانل", "fields": [
            F("title", "text", "العنوان", "🎉 عضو جديد" if w else "👋 عضو غادر", max=256),
            F("description", "textarea", "الوصف",
              "حيّاك الله يا {user}\nنورتنا في **{server}**" if w
              else "غادرنا **{name}**، نتمنى له التوفيق 🤍", max=2000),
            F("color", "color", "اللون", "#B3121B" if w else "#7C0B20"),
            F("image", "image", "الصورة (اختيارية)", ""),
            F("thumb", "toggle", "إظهار صورة العضو", True),
            F("footer", "text", "النص الصغير تحت البانل", "{server}", max=200)]},
        {"title": "تصنيف الأرقام", "fields": [
            F("numbering", "toggle", "إظهار رقم العضو", True),
            F("num_text", "text", "نص الرقم (استخدم {number})",
              "أنت العضو رقم {number} في السيرفر 🎉" if w
              else "العضو رقم {number} هو اللي طلع من السيرفر 💔", max=200)]},
    ]


MODULES = {
    "protection": {
        "title": "الحماية", "icon": "🛡️", "cat": "الحماية والمراقبة",
        "desc": "مضاد سبام وروابط وريد وكلمات ممنوعة",
        "groups": [
            {"title": "الإعدادات العامة", "fields": [
                F("enabled", "toggle", "تفعيل نظام الحماية", False),
                F("log_channel", "channel", "روم لوق الحماية", 0),
                F("exempt_roles", "roles", "رتب معفاة من الحماية", [],
                  hint="الأدمن معفى دايماً"),
                F("strikes", "number", "عدد المخالفات قبل العقوبة", 3, min=1, max=10),
                F("punish", "select", "العقوبة", "timeout", opts=PUNISH),
                F("punish_minutes", "number", "مدة الكتم بالدقائق", 10, min=1, max=40320)]},
            {"title": "مضاد السبام", "fields": [
                F("spam_on", "toggle", "تفعيل مضاد السبام", True),
                F("spam_msgs", "number", "عدد الرسائل", 5, min=2, max=20),
                F("spam_secs", "number", "خلال كم ثانية", 5, min=2, max=60)]},
            {"title": "مضاد الروابط", "fields": [
                F("invites_on", "toggle", "منع روابط دعوات ديسكورد", True),
                F("links_on", "toggle", "منع كل الروابط", False)]},
            {"title": "الكلمات الممنوعة", "fields": [
                F("words_on", "toggle", "تفعيل الكلمات الممنوعة", False),
                F("words", "textarea", "الكلمات", "", hint="كلمة في كل سطر", max=3000)]},
            {"title": "المنشن الجماعي", "fields": [
                F("mass_on", "toggle", "تفعيل مضاد المنشن الجماعي", True),
                F("mass_limit", "number", "أقصى عدد منشنات في رسالة", 5, min=2, max=30)]},
            {"title": "مضاد الريد", "fields": [
                F("raid_on", "toggle", "تفعيل مضاد الريد", False),
                F("raid_joins", "number", "عدد الداخلين", 8, min=3, max=50),
                F("raid_secs", "number", "خلال كم ثانية", 10, min=3, max=120),
                F("raid_action", "select", "الإجراء ضد الداخلين", "kick", opts=ACTIONS)]},
            {"title": "الحسابات الجديدة", "fields": [
                F("newacc_on", "toggle", "منع الحسابات الجديدة", False),
                F("newacc_days", "number", "أقل عمر للحساب بالأيام", 7, min=1, max=365),
                F("newacc_action", "select", "الإجراء", "kick", opts=ACTIONS)]},
        ]},
    "logs": {
        "title": "اللوق", "icon": "📋", "cat": "الحماية والمراقبة",
        "desc": "سجل كامل لكل اللي يصير في السيرفر", "need": ["channel"],
        "groups": [
            {"title": "الإعدادات", "fields": [
                F("enabled", "toggle", "تفعيل اللوق", False),
                F("channel", "channel", "روم اللوق", 0)]},
            {"title": "وش يتسجل؟", "fields": [
                F("msg_delete", "toggle", "الرسائل المحذوفة", True),
                F("msg_edit", "toggle", "الرسائل المعدلة", True),
                F("member_join", "toggle", "دخول الأعضاء", True),
                F("member_leave", "toggle", "خروج الأعضاء", True),
                F("bans", "toggle", "الحظر وفك الحظر", True),
                F("roles", "toggle", "تغيير رتب الأعضاء", True),
                F("voice", "toggle", "الرومات الصوتية", False),
                F("channels", "toggle", "إنشاء وحذف الرومات", True)]}]},
    "welcome": {
        "title": "الترحيب", "icon": "🎉", "cat": "المجتمع",
        "desc": "رسالة ترحيب بالأعضاء الجدد", "groups": wl("welcome"),
        "preview": "embed", "test": True, "need": ["channel"]},
    "leave": {
        "title": "المغادرة", "icon": "👋", "cat": "المجتمع",
        "desc": "رسالة لما يطلع عضو", "groups": wl("leave"),
        "preview": "embed", "test": True, "need": ["channel"]},
    "autoroles": {
        "title": "الرتب التلقائية", "icon": "🎭", "cat": "المجتمع",
        "desc": "رتب تنعطى تلقائياً لكل داخل جديد",
        "groups": [{"title": "الإعدادات", "fields": [
            F("enabled", "toggle", "تفعيل الرتب التلقائية", False),
            F("member_roles", "roles", "رتب الأعضاء", []),
            F("bot_roles", "roles", "رتب البوتات", [])]}]},
}

SOON = [("tickets", "🎫", "التكت"), ("levels", "📈", "المستويات"),
        ("economy", "💰", "الاقتصاد"), ("commands", "⌨️", "الأوامر"),
        ("suggest", "💡", "الاقتراحات")]


def fields(mod):
    for g in MODULES[mod]["groups"]:
        yield from g["fields"]


def defaults(mod):
    return {f["k"]: f["d"] for f in fields(mod)}


def clean(mod, data, guild):
    chans = {c.id for c in guild.text_channels}
    roles = {r.id for r in guild.roles if not r.is_default()}
    out = {}
    for f in fields(mod):
        k, t, d = f["k"], f["t"], f["d"]
        v = data.get(k, d)
        if t == "toggle":
            v = bool(v)
        elif t in ("text", "textarea"):
            v = str(v if v is not None else "").strip()[: f.get("max", 200 if t == "text" else 2000)]
        elif t == "number":
            try:
                v = int(v)
            except (TypeError, ValueError):
                v = d
            v = max(f["min"], min(f["max"], v))
        elif t == "channel":
            v = int(v) if str(v).isdigit() and int(v) in chans else 0
        elif t == "roles":
            v = [int(x) for x in v if str(x).isdigit() and int(x) in roles][:25] if isinstance(v, list) else []
        elif t == "color":
            v = v if isinstance(v, str) and HEX.fullmatch(v) else d
        elif t == "select":
            v = v if v in [o[0] for o in f["opts"]] else d
        elif t == "image":
            v = v if isinstance(v, str) and IMG.fullmatch(v) else ""
        out[k] = v
    return out


# ---------- التخزين ----------
_ready = False
_cache = {}


async def _ensure(db):
    global _ready
    if not _ready:
        await db.conn.execute(
            "CREATE TABLE IF NOT EXISTS settings (guild_id INTEGER NOT NULL, "
            "module TEXT NOT NULL, data TEXT NOT NULL, PRIMARY KEY (guild_id, module))")
        await db.conn.commit()
        _ready = True


async def get(db, gid, mod):
    hit = _cache.get((gid, mod))
    if hit and time.time() - hit[0] < 30:
        return hit[1]
    await _ensure(db)
    cur = await db.conn.execute(
        "SELECT data FROM settings WHERE guild_id = ? AND module = ?", (gid, mod))
    row = await cur.fetchone()
    raw = {}
    if row:
        try:
            raw = json.loads(row["data"])
        except ValueError:
            raw = {}
    d = defaults(mod)
    if isinstance(raw, dict):
        d.update({k: v for k, v in raw.items() if k in d})
    _cache[(gid, mod)] = (time.time(), d)
    return d


async def save(db, gid, mod, data):
    await _ensure(db)
    await db.conn.execute(
        "INSERT INTO settings (guild_id, module, data) VALUES (?, ?, ?) "
        "ON CONFLICT(guild_id, module) DO UPDATE SET data = excluded.data",
        (gid, mod, json.dumps(data, ensure_ascii=False)))
    await db.conn.commit()
    _cache[(gid, mod)] = (time.time(), data)
