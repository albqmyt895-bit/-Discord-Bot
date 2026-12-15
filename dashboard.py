import html
import json
import logging
import os
import re
import secrets
import sqlite3
import threading
import time
from contextlib import closing
from pathlib import Path
from urllib.parse import urlencode

import discord
import httpx
from fastapi import FastAPI, File, Form, Request, UploadFile
from fastapi.responses import (FileResponse, HTMLResponse, JSONResponse,
                               RedirectResponse, Response)
from starlette.middleware.sessions import SessionMiddleware

from database import DEFAULT_TICKET

log = logging.getLogger("bot")

API = "https://discord.com/api/v10"
CLIENT_ID = os.getenv("CLIENT_ID")
CLIENT_SECRET = os.getenv("CLIENT_SECRET")
BASE_URL = (os.getenv("BASE_URL") or "").rstrip("/")
SESSION_SECRET = os.getenv("SESSION_SECRET") or secrets.token_hex(32)
REDIRECT_URI = f"{BASE_URL}/callback"
BOT_PERMS = 8  # Administrator

UPLOAD_DIR = Path("data/uploads")
MAX_IMG = 8 * 1024 * 1024
SESS_DB = "data/sessions.db"
LIFE = 14 * 86400  # مدة بقاء تسجيل الدخول (14 يوم)

e = html.escape

STYLES = {"primary", "secondary", "success", "danger"}
EMOJI_RE = re.compile(
    r"[\U0001F000-\U0001FAFF\u2190-\u21FF\u2300-\u23FF\u2460-\u27BF"
    r"\u2900-\u297F\u2B00-\u2BFF\u3030\u303D\u3297\u3299\u00A9\u00AE"
    r"\u200D\uFE0F\u20E3]{1,8}")
CUSTOM_EMOJI_RE = re.compile(r"<a?:\w{2,32}:\d{15,25}>")
HEX_RE = re.compile(r"#[0-9a-fA-F]{6}")
ID_RE = re.compile(r"[a-f0-9]{8}")

# ====================== الجلسات (محفوظة في ملف، تبقى بعد إعادة التشغيل) ======================
SESSIONS: dict[str, dict] = {}
_lock = threading.Lock()


def _conn():
    os.makedirs("data", exist_ok=True)
    c = sqlite3.connect(SESS_DB, timeout=10)
    c.execute("CREATE TABLE IF NOT EXISTS sessions ("
              "sid TEXT PRIMARY KEY, data TEXT NOT NULL, expires REAL NOT NULL)")
    return c


def sess_save(sid: str, sess: dict):
    try:
        with _lock, closing(_conn()) as c:
            c.execute(
                "INSERT INTO sessions (sid, data, expires) VALUES (?, ?, ?) "
                "ON CONFLICT(sid) DO UPDATE SET data = excluded.data, expires = excluded.expires",
                (sid, json.dumps(sess, ensure_ascii=False), sess["exp"]))
            c.commit()
    except sqlite3.Error:
        log.exception("فشل حفظ الجلسة")


def sess_load(sid: str) -> dict | None:
    try:
        with _lock, closing(_conn()) as c:
            row = c.execute("SELECT data, expires FROM sessions WHERE sid = ?", (sid,)).fetchone()
    except sqlite3.Error:
        return None
    if not row or row[1] < time.time():
        return None
    try:
        d = json.loads(row[0])
    except ValueError:
        return None
    return d if isinstance(d, dict) else None


def sess_delete(sid: str):
    try:
        with _lock, closing(_conn()) as c:
            c.execute("DELETE FROM sessions WHERE sid = ?", (sid,))
            c.commit()
    except sqlite3.Error:
        pass


def sess_purge():
    try:
        with _lock, closing(_conn()) as c:
            c.execute("DELETE FROM sessions WHERE expires < ?", (time.time(),))
            c.commit()
    except sqlite3.Error:
        pass


def get_session(request: Request) -> dict | None:
    sid = request.session.get("sid", "")
    if not sid:
        return None
    s = SESSIONS.get(sid)
    if s is None:
        s = sess_load(sid)
        if s:
            SESSIONS[sid] = s
    if s and s.get("exp", 0) < time.time():
        SESSIONS.pop(sid, None)
        sess_delete(sid)
        return None
    return s


def remember(request: Request, sess: dict):
    sid = request.session.get("sid", "")
    if sid:
        sess_save(sid, sess)


# ====================== سجل الأقسام (أي كوج يقدر يضيف قسم) ======================
CATS = {
    "main": ("🏛️", "أقسام أساسية"),
    "normal": ("🧩", "أقسام عادية"),
    "sub": ("✨", "أقسام فرعية"),
}
# "menu" = يظهر في القائمة بدل صفحة الأقسام
DEFAULT_CAT = {"tickets": "main", "protection": "main", "backups": "menu"}
SECTIONS: list = []


def register_section(key, order, icon, title, desc, href, cat=None):
    SECTIONS[:] = [s for s in SECTIONS if s["key"] != key]
    SECTIONS.append({"key": key, "order": order, "icon": icon, "title": title, "desc": desc,
                     "href": href, "cat": cat or DEFAULT_CAT.get(key, "main")})
    SECTIONS.sort(key=lambda s: s["order"])


register_section("tickets", 1, "🎫", "التكتات", "لوحة تذاكر الدعم: أزرار واستبيان ونسخ للمحادثات", "/g/{gid}/tickets")


def in_cat(cat: str) -> list:
    return [s for s in SECTIONS if s["cat"] == cat]


def home_boxes(gid: int) -> str:
    out = ""
    for key, (icon, title) in CATS.items():
        names = " • ".join(s["title"] for s in in_cat(key))
        out += (f'<div class="card sec"><div class="ic">{icon}</div><h3>{title}</h3>'
                f'<p>{e(names)}</p><a class="btn sm" href="/g/{gid}/c/{key}">دخول</a></div>')
    return out


def category_cards(gid: int, cat: str) -> str:
    out = "".join(
        f'<div class="card sec"><div class="ic">{s["icon"]}</div><h3>{e(s["title"])}</h3>'
        f'<p>{e(s["desc"])}</p><a class="btn sm" href="{s["href"].format(gid=gid)}">تعديل</a></div>'
        for s in in_cat(cat))
    return out or '<div class="card empty" style="grid-column:1/-1">📭 فاضي للحين</div>'


def menu_items(sess: dict) -> str:
    gid = sess.get("gid")
    out = '<a href="/server"><span>🏰 سيرفري</span></a>'
    if gid:
        out += "".join(f'<a href="{s["href"].format(gid=gid)}"><span>{s["icon"]} {e(s["title"])}</span></a>'
                       for s in in_cat("menu"))
    return out


# ====================== الصفحة الأولى ======================
LANDING = r'''<!DOCTYPE html>
<html lang="ar" dir="rtl">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<meta name="theme-color" content="#080808">
<title>OITSHR | Royal Experience</title>
<link href="https://fonts.googleapis.com/css2?family=Cairo:wght@400;500;600;700;800;900&display=swap" rel="stylesheet">
<style>
:root{--red:#a30d26;--gold:#c8a45d;--black:#080808}
*{box-sizing:border-box;margin:0;padding:0}
body{font-family:'Cairo',sans-serif;background:var(--black);color:#fff;min-height:100vh;overflow-x:hidden}
body:before{content:"";position:fixed;inset:0;z-index:-2;background:radial-gradient(ellipse at 50% 35%,#5d071a55,transparent 48%),radial-gradient(ellipse at 10% 90%,#8b102322,transparent 40%),linear-gradient(145deg,#090909,#10090b 55%,#050505)}
body:after{content:"";position:fixed;inset:0;z-index:-1;opacity:.12;pointer-events:none;background-image:linear-gradient(#ffffff12 1px,transparent 1px),linear-gradient(90deg,#ffffff12 1px,transparent 1px);background-size:55px 55px}
header{width:min(1150px,92%);margin:25px auto;padding:15px 22px;border:1px solid #c8a45d38;border-radius:16px;background:#ffffff08;backdrop-filter:blur(18px);display:flex;align-items:center;justify-content:space-between}
.logo{font-size:25px;font-weight:900;letter-spacing:4px;color:var(--gold);text-shadow:0 0 22px #c8a45d55}
.status{color:#b8a98e;font-size:12px;display:flex;align-items:center;gap:9px}
.dot{width:7px;height:7px;border-radius:50%;background:#c8a45d;box-shadow:0 0 12px #c8a45d}
.hero{width:min(1000px,92%);margin:85px auto 70px;text-align:center;animation:appear 1.1s ease both}
.emblem{width:100px;height:100px;margin:0 auto 27px;border:1px solid #c8a45d99;transform:rotate(45deg);display:grid;place-items:center;box-shadow:0 0 45px #9b102633,inset 0 0 25px #c8a45d15;background:linear-gradient(135deg,#310712,#0b0809)}
.emblem span{transform:rotate(-45deg);color:var(--gold);font-size:39px;font-weight:900}
.overline{color:var(--gold);font-size:12px;letter-spacing:5px;font-weight:700;margin-bottom:15px}
h1{font-size:clamp(48px,10vw,100px);font-weight:900;letter-spacing:8px;line-height:1.25;background:linear-gradient(110deg,#fff2cf,#c8a45d 42%,#fff0c4 65%,#9d6b30);-webkit-background-clip:text;background-clip:text;color:transparent;filter:drop-shadow(0 8px 30px #c8a45d22)}
.line{width:130px;height:1px;margin:24px auto;background:linear-gradient(90deg,transparent,var(--gold),transparent)}
.description{color:#bcb4b2;font-size:15px;line-height:2.2;max-width:600px;margin:0 auto}
.login{display:inline-flex;align-items:center;justify-content:center;gap:12px;margin-top:35px;padding:15px 35px;border:1px solid #d9b66f;border-radius:9px;background:linear-gradient(110deg,#7c0b20,#3b0711);color:#fff;text-decoration:none;font-weight:800;font-family:inherit;font-size:14px;box-shadow:0 0 30px #9b102633,inset 0 1px #ffffff25;transition:.3s}
.login:hover{transform:translateY(-4px);box-shadow:0 10px 40px #b0183b55;background:linear-gradient(110deg,#a20e2b,#570817)}
.login svg{width:21px;height:21px;fill:white}
.note{margin-top:14px;color:#716a66;font-size:11px}
.features{width:min(950px,92%);margin:0 auto 75px;display:grid;grid-template-columns:repeat(3,1fr);gap:16px}
.feature{padding:27px 18px;text-align:center;border:1px solid #c8a45d28;background:linear-gradient(145deg,#ffffff0b,#ffffff03);border-radius:14px;backdrop-filter:blur(12px);transition:.3s}
.feature:hover{border-color:#c8a45d88;transform:translateY(-5px);background:#8c102018}
.feature .symbol{font-size:25px;color:var(--gold);margin-bottom:12px}
.feature h3{font-size:15px;margin-bottom:8px;color:#eee0c3}
.feature p{font-size:12px;color:#938b87;line-height:2}
footer{border-top:1px solid #ffffff12;padding:22px;text-align:center;color:#69615d;font-size:11px;letter-spacing:1px}
footer span{color:var(--gold)}
@keyframes appear{from{opacity:0;transform:translateY(25px)}to{opacity:1;transform:translateY(0)}}
@media(max-width:650px){.hero{margin:70px auto 55px}.features{grid-template-columns:1fr;max-width:390px}header{margin-top:14px}.status{font-size:10px}h1{letter-spacing:4px}}
</style>
</head>
<body>
<header><div class="logo">OITSHR</div><div class="status"><span class="dot"></span> عالم OITSHR الرسمي</div></header>
<main>
<section class="hero">
<div class="emblem"><span>O</span></div>
<div class="overline">THE ROYAL EXPERIENCE</div>
<h1>OITSHR</h1>
<div class="line"></div>
<p class="description">السلام عليكم في بوتي المتواضع، فيه تقريباً كل الأوامر الحلوة، وبس إن شاء الله يفيدكم.<br>عالم مختلف، تجربة استثنائية، وفخامة تليق بك.</p>
<a class="login" href="/login"><svg viewBox="0 0 24 24"><path d="M19.7 5.3a19.8 19.8 0 0 0-4.9-1.5l-.6 1.2a18 18 0 0 0-5.4 0l-.6-1.2a19.8 19.8 0 0 0-4.9 1.5C.2 9.1-.6 12.8-.2 16.4a20 20 0 0 0 6 3l1.3-2.1-2-1a13 13 0 0 0 .5-.4 14 14 0 0 0 12.8 0l.5.4-2 1 1.3 2.1a20 20 0 0 0 6-3c.5-4.2-.8-7.8-4.5-11.1ZM8.5 14.5c-1 0-1.8-.9-1.8-2s.8-2 1.8-2 1.8.9 1.8 2-.8 2-1.8 2Zm7 0c-1 0-1.8-.9-1.8-2s.8-2 1.8-2 1.8.9 1.8 2-.8 2-1.8 2Z"/></svg>تسجيل الدخول عبر Discord</a>
<p class="note">بوابتك إلى تجربة OITSHR</p>
</section>
<section class="features">
<div class="feature"><div class="symbol">♛</div><h3>الأوامر</h3><p>مجموعة من الأوامر المميزة لتجربة أفضل.</p></div>
<div class="feature"><div class="symbol">✧</div><h3>الحماية</h3><p>تجربة منظمة واهتمام بسلامة مجتمعك.</p></div>
<div class="feature"><div class="symbol">◇</div><h3>التفاعل</h3><p>أدوات تفاعلية تضيف لمجتمعك طابعاً مختلفاً.</p></div>
</section>
</main>
<footer><span>OITSHR</span> — THE ROYAL EXPERIENCE<br>ALL RIGHTS RESERVED © 2026</footer>
</body>
</html>
'''

# ====================== تصميم باقي الصفحات ======================
CSS = """
@import url('https://fonts.googleapis.com/css2?family=Cairo:wght@400;600;700;800;900&display=swap');
*{box-sizing:border-box;-webkit-tap-highlight-color:transparent}
html{scroll-behavior:smooth}
body{margin:0;font-family:'Cairo',system-ui,sans-serif;color:#f3ead7;min-height:100vh;background:radial-gradient(ellipse at 50% 0,#5d071a66,transparent 50%),radial-gradient(ellipse at 10% 100%,#8b102333,transparent 45%),#080808;background-attachment:fixed}
a{color:inherit;text-decoration:none}
h1{font-size:22px;margin:0;color:#e8cf9a}
h3{margin:0 0 8px;font-size:17px;color:#e8cf9a}
.wrap{max-width:720px;margin:0 auto;padding:18px 16px 70px}
.row{display:flex;justify-content:space-between;align-items:center;gap:10px;margin-bottom:14px}
.muted{color:#b8a98e;font-size:13px}
.sh{font-weight:800;color:#e8cf9a;font-size:18px;margin:6px 0 10px}
.lbl{font-weight:800;color:#e8cf9a}.lbl.s{margin-top:14px;font-size:13px;color:#d9c28f}
.btn{display:inline-block;background:linear-gradient(110deg,#7c0b20,#3b0711);color:#fff;border:1px solid #d9b66f;border-radius:12px;padding:13px 22px;font:inherit;font-weight:800;cursor:pointer;text-align:center;box-shadow:0 0 24px #9b102633}
.btn:disabled{opacity:.4;cursor:not-allowed}
.btn.alt{background:#ffffff0a;color:#e8cf9a;border:1px solid #c8a45d55;box-shadow:none}
.btn.sm{padding:9px 15px;font-size:14px}
.btn.wide{width:100%}
.top{position:sticky;top:0;z-index:50;height:64px;background:#0c0708ee;backdrop-filter:blur(14px);display:flex;align-items:center;justify-content:space-between;padding:0 14px;border-bottom:1px solid #c8a45d38}
.hb{width:46px;height:46px;border:1px solid #c8a45d44;border-radius:13px;background:#ffffff0a;display:flex;flex-direction:column;gap:5px;align-items:center;justify-content:center;cursor:pointer}
.hb i{display:block;width:22px;height:3px;background:#c8a45d;border-radius:3px}
.chip{display:flex;align-items:center;gap:10px;background:#ffffff0a;border:1px solid #c8a45d44;border-radius:30px;padding:5px 6px 5px 16px;max-width:60vw}
.chip img{width:38px;height:38px;border-radius:50%;object-fit:cover;border:2px solid #c8a45d}
.chip span{font-weight:700;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.menu{position:fixed;top:70px;right:12px;width:min(310px,92vw);background:#0f0809;border:1px solid #c8a45d55;border-radius:18px;overflow:hidden;z-index:60;box-shadow:0 20px 50px #000a;display:none}
.menu.open{display:block}
.menu h3{margin:0;padding:16px 18px;background:linear-gradient(110deg,#7c0b20,#3b0711);color:#e8cf9a;font-size:20px;border-bottom:1px solid #c8a45d55}
.menu a,.menu button{display:flex;align-items:center;justify-content:space-between;width:100%;padding:16px 18px;border:0;border-top:1px solid #c8a45d1f;background:none;color:inherit;font:inherit;font-size:17px;cursor:pointer;text-align:right}
.menu a:active,.menu button:active{background:#a30d2633}
.menu .cf{background:linear-gradient(110deg,#7c0b20,#3b0711);color:#fff;justify-content:center;font-weight:800;font-size:16px;border-top:1px solid #c8a45d55}
.tag{font-size:11px;background:#c8a45d22;color:#c8a45d;border:1px solid #c8a45d55;padding:3px 10px;border-radius:20px;font-weight:800}
.card{background:linear-gradient(145deg,#ffffff0b,#ffffff03);border:1px solid #c8a45d33;border-radius:18px;padding:16px;margin-bottom:14px}
.card.ok{background:#12351f;border-color:#2c6b45}
.card.err{background:#2a0508;border-color:#a30d26}
.card.empty{text-align:center;color:#b8a98e;padding:36px 16px;border-style:dashed}
label{display:block;margin:14px 0 6px;color:#d9c28f;font-size:14px}
input,textarea,select{width:100%;background:#0b0607;color:#fff;border:1px solid #c8a45d3d;border-radius:12px;padding:12px;font:inherit}
input[type=color]{height:48px;padding:4px}
input[type=checkbox]{width:auto}
.gi{width:46px;height:46px;border-radius:50%;object-fit:cover;flex:none}
.gi.ph{background:#c8a45d;color:#080808;display:flex;align-items:center;justify-content:center;font-weight:800;font-size:20px}
.g .gn{flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.srv{display:flex;align-items:center;gap:14px}
.srv img,.srv .ph{width:72px;height:72px;border-radius:50%;object-fit:cover;border:2px solid #c8a45d;flex:none}
.srv .ph{background:#c8a45d;color:#080808;display:flex;align-items:center;justify-content:center;font-weight:800;font-size:30px}
.srv b{font-size:20px;color:#fff2cf}
.grid2{display:grid;grid-template-columns:1fr 1fr;gap:12px;margin-bottom:14px}
.sc{text-align:center;margin:0}.sc b{display:block;font-size:28px;color:#e8cf9a}.sc span{font-size:13px;color:#b8a98e}
.kv{display:flex;justify-content:space-between;gap:12px;padding:12px 0;border-top:1px solid #c8a45d1f}
.kv:first-child{border-top:0}.kv span{color:#b8a98e}.kv b{color:#f3ead7;text-align:left}
.secs{display:grid;grid-template-columns:1fr 1fr;gap:12px}
.sec{text-align:center;display:flex;flex-direction:column;align-items:center;gap:8px;margin:0}
.sec .ic{font-size:46px}.sec h3{margin:0}
.sec p{margin:0;font-size:12px;color:#b8a98e;min-height:36px}
.imgrow{display:flex;gap:10px;align-items:center;flex-wrap:wrap;margin-bottom:10px}
.chk{display:flex;gap:6px;align-items:center;margin:0}
.dc{background:#313338;color:#dbdee1;border-radius:10px;padding:12px;margin-top:8px}
.dcbar{border-inline-start:5px solid var(--c,#b3121b);background:#2b2d31;border-radius:6px;padding:12px}
.dct{font-weight:700;color:#fff;margin-bottom:6px}
.dcd{font-size:14px;white-space:pre-wrap;line-height:1.9}
.dcbar img{max-width:100%;border-radius:8px;margin-top:10px;display:none}
.pbrow{display:flex;flex-wrap:wrap;gap:6px;margin-top:8px}
.pbn{padding:8px 14px;border-radius:6px;font-size:14px;font-weight:600;color:#fff;cursor:pointer}
.pbn.dis{opacity:.5;cursor:not-allowed}
.it{display:flex;align-items:center;gap:10px;background:#140a0d;border:1px solid #c8a45d1f;border-radius:12px;padding:9px 12px;margin-top:8px}
.it input{border:0;background:transparent;padding:4px}
.x{border:0;background:#ffffff14;color:#e8cf9a;border-radius:8px;width:30px;height:30px;cursor:pointer;flex:none}
.chips{display:flex;flex-wrap:wrap;gap:8px}
.chipc{margin:0}.chipc input{display:none}
.chipc span{display:block;padding:8px 14px;border-radius:20px;background:#140a0d;border:1px solid #c8a45d33;font-size:14px}
.chipc input:checked + span{background:#c8a45d;color:#080808;font-weight:800}
.sep{height:1px;background:#c8a45d2b;margin:18px 0}
.ov{position:fixed;inset:0;background:rgba(0,0,0,.7);display:none;align-items:flex-end;z-index:100}
.ov.open{display:flex}
.sheet{background:#0f0809;border-top:1px solid #c8a45d55;width:100%;max-width:720px;margin:0 auto;max-height:90vh;overflow:auto;border-radius:24px 24px 0 0;padding:20px}
.steps{display:flex;gap:8px;overflow-x:auto;padding:4px 0 12px}
.stb{flex:none;border:1px solid #c8a45d44;background:#ffffff0a;color:#d9c28f;border-radius:30px;padding:8px 14px;font:inherit;font-size:13px;cursor:pointer;white-space:nowrap}
.stb.on{background:linear-gradient(110deg,#7c0b20,#3b0711);color:#fff;border-color:#d9b66f}
.stb.ok:after{content:" ✓";color:#c8a45d}
.stp{display:none}.stp.on{display:block}
.bc{background:#140a0d;border:1px solid #c8a45d33;border-radius:16px;padding:12px;margin-top:10px}
.bc.off{opacity:.55}
.g2{display:grid;grid-template-columns:1fr 84px;gap:8px}
.g2 input{background:#0b0607;border:1px solid #c8a45d3d}
.imgbox{background:#0b0607;border:1px dashed #c8a45d55;border-radius:14px;padding:10px;text-align:center;margin-bottom:12px;min-height:90px;display:flex;align-items:center;justify-content:center}
.imgbox img{max-width:100%;max-height:220px;border-radius:10px;display:none}
pre.orig{background:#0b0607;border:1px solid #c8a45d33;border-radius:12px;padding:12px;white-space:pre-wrap;font-family:inherit;color:#d9c28f;line-height:2;margin:8px 0}
.toast{position:fixed;bottom:24px;left:50%;transform:translateX(-50%) translateY(30px);background:#0f0809;color:#e8cf9a;border:1px solid #c8a45d;border-radius:14px;padding:12px 20px;opacity:0;pointer-events:none;transition:.3s;z-index:200;max-width:90vw;text-align:center}
.toast.on{opacity:1;transform:translateX(-50%) translateY(0)}
"""

MENU_JS = ("<script>(function(){var b=document.getElementById('hb'),m=document.getElementById('menu'),"
           "l=document.getElementById('lo'),f=document.getElementById('lof');"
           "b.onclick=function(v){v.stopPropagation();m.classList.toggle('open');f.style.display='none'};"
           "l.onclick=function(v){v.stopPropagation();f.style.display=f.style.display==='block'?'none':'block'};"
           "document.addEventListener('click',function(v){if(!m.contains(v.target)){m.classList.remove('open');f.style.display='none'}})})();</script>")


def fill(tpl: str, **kw) -> str:
    return re.sub(r"__([A-Z]+)__", lambda m: kw.get(m.group(1), m.group(0)), tpl)


def page(title: str, body: str, status: int = 200) -> HTMLResponse:
    doc = ('<!doctype html><html lang="ar" dir="rtl"><head><meta charset="utf-8">'
           '<meta name="viewport" content="width=device-width,initial-scale=1">'
           '<meta name="theme-color" content="#080808">'
           f'<title>{e(title)}</title><style>{CSS}</style></head><body>{body}</body></html>')
    return HTMLResponse(doc, status_code=status, headers={"Cache-Control": "no-store"})


def app_page(sess: dict, title: str, body: str, status: int = 200) -> HTMLResponse:
    top = (f'<header class="top"><button class="hb" id="hb" aria-label="القائمة"><i></i><i></i><i></i></button>'
           f'<div class="chip"><img src="{e(sess["avatar"])}" alt=""><span>{e(sess["user"])}</span></div></header>'
           f'<nav class="menu" id="menu"><h3>القائمة</h3>'
           f'{menu_items(sess)}'
           f'<button type="button" id="lo"><span>🚪 تسجيل الخروج</span></button>'
           f'<form method="post" action="/logout" id="lof" style="display:none">'
           f'<input type="hidden" name="csrf" value="{e(sess["csrf"])}">'
           f'<button type="submit" class="cf">⚠️ متأكد من تسجيل الخروج</button></form></nav>')
    return page(title, f'{top}<main class="wrap">{body}</main>{MENU_JS}', status)


def csrf_ok(sess: dict, token: str) -> bool:
    return secrets.compare_digest(token.encode(), sess["csrf"].encode())


def avatar_url(u: dict) -> str:
    if u.get("avatar"):
        ext = "gif" if u["avatar"].startswith("a_") else "png"
        return f"https://cdn.discordapp.com/avatars/{u['id']}/{u['avatar']}.{ext}?size=256"
    return f"https://cdn.discordapp.com/embed/avatars/{(int(u['id']) >> 22) % 6}.png"


def jerr(msg: str, code: int = 400) -> JSONResponse:
    return JSONResponse({"ok": False, "error": msg}, status_code=code)


def json_for_script(obj) -> str:
    return (json.dumps(obj, ensure_ascii=False)
            .replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026"))


# ====================== تنظيف المدخلات ======================
def clean_emoji(s) -> str:
    s = str(s or "").strip()
    return s if (EMOJI_RE.fullmatch(s) or CUSTOM_EMOJI_RE.fullmatch(s)) else ""


def clean_style(s, default: str = "primary") -> str:
    return s if s in STYLES else default


def sniff(data: bytes) -> str | None:
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if data.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if data[:4] == b"GIF8":
        return "gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    return None


async def handle_image(old: str, image_url: str, remove: bool, upload) -> str:
    new = old
    if upload is not None and upload.filename:
        data = await upload.read(MAX_IMG + 1)
        if len(data) > MAX_IMG:
            raise ValueError("الصورة أكبر من 8MB")
        ext = sniff(data)
        if not ext:
            raise ValueError("نوع الصورة غير مدعوم (PNG أو JPG أو GIF أو WEBP)")
        name = f"{secrets.token_hex(16)}.{ext}"
        (UPLOAD_DIR / name).write_bytes(data)
        new = f"/uploads/{name}"
    elif remove:
        new = ""
    else:
        u = image_url.strip()
        if u:
            if not u.startswith("https://") or len(u) > 500:
                raise ValueError("رابط الصورة لازم يبدأ بـ https://")
            new = u
    if old.startswith("/uploads/") and new != old:
        (UPLOAD_DIR / old.rsplit("/", 1)[-1]).unlink(missing_ok=True)
    return new


def sanitize(old: dict, data: dict, guild: discord.Guild):
    """يرجع (الإعدادات الجديدة, رسالة خطأ)"""
    new = dict(old)

    if "title" in data:
        t = str(data["title"]).strip()[:80]
        if not t:
            return None, "اكتب اسم التكت."
        new["title"] = t
    if "description" in data:
        new["description"] = str(data["description"]).strip()[:1500]
    if "color" in data:
        c = str(data["color"])
        new["color"] = c if HEX_RE.fullmatch(c) else old["color"]

    if "panel_buttons" in data:
        raw = data["panel_buttons"]
        if not isinstance(raw, list):
            return None, "بيانات الأزرار غير صحيحة."
        btns, seen = [], set()
        for b in raw[:6]:
            if not isinstance(b, dict):
                continue
            label = str(b.get("label", "")).strip()[:80]
            if not label:
                return None, "كل زر لازم يكون له اسم."
            bid = str(b.get("id", ""))
            if not ID_RE.fullmatch(bid) or bid in seen:
                bid = secrets.token_hex(4)
            seen.add(bid)
            sv = b.get("survey")
            survey = ([str(q).strip()[:45] for q in sv if str(q).strip()][:5]
                      if isinstance(sv, list) else [])
            btns.append({"id": bid, "label": label, "emoji": clean_emoji(b.get("emoji")),
                         "style": clean_style(b.get("style")), "survey": survey})
        if not btns:
            return None, "لازم تضيف زر واحد على الأقل."
        new["panel_buttons"] = btns

    if "inside" in data:
        raw = data["inside"]
        if not isinstance(raw, dict):
            return None, "بيانات الأزرار الداخلية غير صحيحة."
        ins = {}
        for kind, dflt in DEFAULT_TICKET["inside"].items():
            r = raw.get(kind) if isinstance(raw.get(kind), dict) else {}
            ins[kind] = {
                "label": str(r.get("label", dflt["label"])).strip()[:80] or dflt["label"],
                "emoji": clean_emoji(r.get("emoji")),
                "style": clean_style(r.get("style"), dflt["style"]),
                "on": True if kind in ("claim", "close") else bool(r.get("on")),
            }
        new["inside"] = ins

    if "info" in data:
        new["info"] = str(data["info"]).strip()[:1500] or DEFAULT_TICKET["info"]

    if "support_roles" in data:
        raw = data["support_roles"]
        valid = {r.id for r in guild.roles if not r.is_default()}
        ids = ([int(x) for x in raw if str(x).isdigit() and int(x) in valid][:10]
               if isinstance(raw, list) else [])
        if not ids:
            return None, "اختر رتبة إدارة واحدة على الأقل."
        new["support_roles"] = ids
    return new, None


async def read_json(request: Request) -> dict | None:
    try:
        ln = int(request.headers.get("content-length") or 0)
    except ValueError:
        ln = 0
    if ln > 200_000:
        return None
    try:
        d = await request.json()
    except Exception:
        return None
    return d if isinstance(d, dict) else None


# ====================== قالب صفحة التكت (7 أقسام) ======================
EDITOR = r"""
<div class="row"><h1>🎫 __GNAME__</h1><a class="btn alt sm" href="/g/__GID__/c/main">رجوع</a></div>
<div class="steps" id="steps"></div>
<div id="msg"></div>

<section class="stp card" id="s1">
  <h3>1️⃣ معلومات التكت</h3>
  <label>اسم التكت</label>
  <input id="t_title" maxlength="80">
  <label>الوصف</label>
  <textarea id="t_desc" rows="4" maxlength="1500"></textarea>
  <label>اللون</label>
  <input type="color" id="t_color">
  <br><br><button type="button" class="btn wide" data-save="1">💾 حفظ والتالي</button>
</section>

<section class="stp card" id="s2">
  <h3>2️⃣ صورة التكت</h3>
  <p class="muted">اختيارية، تقدر تتخطاها وتضغط حفظ.</p>
  <div class="imgbox"><img id="im_prev" alt=""><div id="im_none" class="muted">بدون صورة</div></div>
  <div class="imgrow">
    <label class="btn alt sm" for="im_file" style="margin:0">📷 اختر من المعرض</label>
    <input type="file" id="im_file" accept="image/*" hidden>
    <label class="chk"><input type="checkbox" id="im_rm"> بدون صورة</label>
  </div>
  <input id="im_url" placeholder="أو الصق رابط صورة https://...">
  <br><br><button type="button" class="btn wide" id="save2">💾 حفظ والتالي</button>
</section>

<section class="stp card" id="s3">
  <h3>3️⃣ الأزرار (خارج التكت)</h3>
  <p class="muted">أزرار اللوحة اللي يضغطها العضو عشان يفتح تذكرة. حد أقصى 6 • <b id="bcount"></b></p>
  <div id="bl"></div>
  <br>
  <button type="button" class="btn alt wide" id="addb">➕ إضافة زر</button>
  <br><br><button type="button" class="btn wide" data-save="3">💾 حفظ والتالي</button>
</section>

<section class="stp card" id="s4">
  <h3>4️⃣ الأزرار داخل التكت</h3>
  <p class="muted">الاستلام والإغلاق إجباريين وما تقدر تشيلهم. الباقي اختياري، فعّل اللي تبيه.</p>
  <div id="il"></div>
  <br><button type="button" class="btn wide" data-save="4">💾 حفظ والتالي</button>
</section>

<section class="stp card" id="s5">
  <h3>5️⃣ رسالة معلومات التذكرة</h3>
  <p class="muted">النص اللي يطلع داخل التذكرة. الكلمات بين الأقواس تتبدل تلقائياً:<br>
  <b>{user}</b> صاحب التكت • <b>{type}</b> نوع التكت • <b>{staff}</b> المسؤول • <b>{status}</b> الحالة • <b>{time}</b> وقت الإنشاء</p>
  <textarea id="info" rows="8" maxlength="1500"></textarea>
  <div class="lbl s">النص الأصلي (انسخه والصقه فوق إذا ما تعرف وش تكتب)</div>
  <pre class="orig" id="orig"></pre>
  <div class="row" style="margin:0">
    <button type="button" class="btn alt sm" id="copyb">📋 نسخ</button>
    <button type="button" class="btn alt sm" id="resb">↩️ استرجاع الأصلي</button>
  </div>
  <br><button type="button" class="btn wide" data-save="5">💾 حفظ والتالي</button>
</section>

<section class="stp card" id="s6">
  <h3>6️⃣ تحديد الرتب</h3>
  <p class="muted">رتب الإدارة: هذي الرتب بس هي اللي تقدر تستلم وتغلق التذاكر، وهي اللي تنمنشن بزر «منشن الإدارة».</p>
  <div class="chips" id="rl"></div>
  <br><button type="button" class="btn wide" data-save="6">💾 حفظ والتالي</button>
</section>

<section class="stp card" id="s7">
  <h3>7️⃣ المعاينة والإرسال</h3>
  <div class="lbl">👁️ جرّب التكت بنفسك</div>
  <div id="sim"></div>
  <div class="sep"></div>
  <h3>🚀 الإرسال</h3>
  <label>الروم اللي تنرسل فيه لوحة التكت</label><select id="sel_ch"></select>
  <label>الكاتيقوري (وين تنفتح التذاكر)</label><select id="sel_cat"></select>
  <label>روم اللوق (نسخة التذاكر المغلقة)</label><select id="sel_log"></select>
  <label>أقصى عدد تذاكر مفتوحة للعضو</label>
  <input type="number" id="max_open" min="1" max="5">
  <br><br><button type="button" class="btn wide" id="sendb">🚀 أرسل</button>
</section>

<div class="ov" id="qov"><div class="sheet" id="qsheet"></div></div>
<div class="toast" id="toast"></div>

<script>
(function(){
var S=__INIT__;
var SAVE='/api/'+S.gid+'/tickets/save',IMG='/api/'+S.gid+'/tickets/image',SEND='/api/'+S.gid+'/tickets/send';
var NAMES=['المعلومات','الصورة','الأزرار','داخل التكت','رسالة التذكرة','الرتب','المعاينة'];
var COL={primary:'#5865f2',secondary:'#4e5058',success:'#248046',danger:'#da373c'};
var SN=[['primary','أزرق'],['secondary','رمادي'],['success','أخضر'],['danger','أحمر']];
var KN={claim:'استلام التذكرة',close:'إغلاق التذكرة',add:'إضافة عضو',remove:'إزالة عضو',mention:'منشن الإدارة'};
var KEYS=['claim','close','add','remove','mention'];
var cur=1,done={},file=null,tt;
S.imgSaved=S.image||'';

function $(i){return document.getElementById(i)}
function el(t,c,x){var n=document.createElement(t);if(c)n.className=c;if(x!==undefined)n.textContent=x;return n}
function toast(t){var b=$('toast');b.textContent=t;b.classList.add('on');clearTimeout(tt);tt=setTimeout(function(){b.classList.remove('on')},2600)}
function msg(k,t){var m=$('msg');m.textContent='';if(!t)return;m.appendChild(el('div','card '+(k==='ok'?'ok':'err'),t))}
function post(url,body){
  var o={method:'POST',credentials:'same-origin',headers:{'X-CSRF':S.csrf}};
  if(body instanceof FormData){o.body=body}else{o.headers['Content-Type']='application/json';o.body=JSON.stringify(body)}
  return fetch(url,o).then(function(r){return r.json()}).catch(function(){return {ok:false,error:'تعذر الاتصال بالسيرفر، حاول مرة ثانية.'}});
}

/* ---------- التنقل ---------- */
function tabs(){
  var s=$('steps');s.textContent='';
  NAMES.forEach(function(n,i){
    var b=el('button','stb'+(cur===i+1?' on':'')+(done[i+1]?' ok':''),(i+1)+'. '+n);
    b.type='button';b.onclick=function(){go(i+1)};s.appendChild(b)});
}
function go(n){
  cur=n;msg('');
  for(var i=1;i<=7;i++)$('s'+i).classList.toggle('on',i===n);
  tabs();
  if(n===7)simReset();
  window.scrollTo(0,0);
}

/* ---------- عناصر مشتركة ---------- */
function field(ph,val,max,fn){var i=document.createElement('input');i.placeholder=ph;i.maxLength=max;i.value=val||'';i.oninput=function(){fn(this.value)};return i}
function styleSel(o){var s=document.createElement('select');SN.forEach(function(p){var op=document.createElement('option');op.value=p[0];op.textContent=p[1];s.appendChild(op)});s.value=o.style;s.onchange=function(){o.style=this.value};return s}
function rid(){var s='';for(var i=0;i<8;i++)s+='0123456789abcdef'.charAt(Math.floor(Math.random()*16));return s}

/* ---------- 1: المعلومات ---------- */
$('t_title').value=S.title;$('t_desc').value=S.description;$('t_color').value=S.color;
$('t_title').oninput=function(){S.title=this.value};
$('t_desc').oninput=function(){S.description=this.value};
$('t_color').oninput=function(){S.color=this.value};

/* ---------- 2: الصورة ---------- */
function imgPrev(){var p=$('im_prev'),n=$('im_none');
  if(S.image){p.src=S.image;p.style.display='block';n.style.display='none'}
  else{p.removeAttribute('src');p.style.display='none';n.style.display='block'}}
$('im_file').onchange=function(){var f=this.files[0];if(!f)return;file=f;$('im_rm').checked=false;$('im_url').value='';
  var r=new FileReader();r.onload=function(){S.image=r.result;imgPrev()};r.readAsDataURL(f)};
$('im_url').oninput=function(){var v=this.value.trim();file=null;$('im_file').value='';$('im_rm').checked=false;
  S.image=(v.indexOf('https://')===0)?v:S.imgSaved;imgPrev()};
$('im_rm').onchange=function(){if(this.checked){file=null;$('im_file').value='';$('im_url').value='';S.image=''}else{S.image=S.imgSaved}imgPrev()};
$('save2').onclick=function(){
  var fd=new FormData();fd.append('x','1');
  if(file)fd.append('image_file',file);
  else if($('im_rm').checked)fd.append('remove_image','1');
  else if($('im_url').value.trim())fd.append('image_url',$('im_url').value.trim());
  post(IMG,fd).then(function(r){
    if(r.ok){S.image=r.image;S.imgSaved=r.image;file=null;$('im_file').value='';$('im_rm').checked=false;$('im_url').value='';imgPrev();done[2]=true;go(3)}
    else{S.image=S.imgSaved;imgPrev();msg('err',r.error)}});
};

/* ---------- 3: أزرار اللوحة ---------- */
function renderBtns(){
  var c=$('bl');c.textContent='';
  S.panel_buttons.forEach(function(b,i){
    var card=el('div','bc'),top=el('div','row'),g=el('div','g2');
    top.style.marginBottom='8px';
    top.appendChild(el('b','','🔘 زر '+(i+1)));
    var d=el('button','x','✕');d.type='button';d.onclick=function(){S.panel_buttons.splice(i,1);renderBtns()};
    top.appendChild(d);card.appendChild(top);
    g.appendChild(field('اسم الزر',b.label,80,function(v){b.label=v}));
    g.appendChild(field('😀',b.emoji,40,function(v){b.emoji=v}));
    card.appendChild(g);
    var sw=styleSel(b);sw.style.marginTop='8px';card.appendChild(sw);
    var q=el('div','');q.style.marginTop='10px';
    if(b.survey.length){
      q.appendChild(el('div','lbl s','📝 استبيان هذا الزر'));
      b.survey.forEach(function(t,j){
        var r=el('div','it');
        r.appendChild(field('اكتب السؤال (حد أقصى 45 حرف)',t,45,function(v){b.survey[j]=v}));
        var x=el('button','x','✕');x.type='button';x.onclick=function(){b.survey.splice(j,1);renderBtns()};
        r.appendChild(x);q.appendChild(r)});
      if(b.survey.length<5){var a=el('button','btn alt sm','➕ سؤال');a.type='button';a.style.marginTop='8px';a.onclick=function(){b.survey.push('');renderBtns()};q.appendChild(a)}
    }else{
      var a2=el('button','btn alt sm wide','📝 إضافة استبيان لهذا الزر');a2.type='button';a2.onclick=function(){b.survey.push('');renderBtns()};q.appendChild(a2)}
    card.appendChild(q);c.appendChild(card)});
  $('bcount').textContent=S.panel_buttons.length+' / 6';
  $('addb').disabled=S.panel_buttons.length>=6;
}
$('addb').onclick=function(){if(S.panel_buttons.length>=6)return;S.panel_buttons.push({id:rid(),label:'',emoji:'',style:'primary',survey:[]});renderBtns()};

/* ---------- 4: أزرار داخل التكت ---------- */
function renderInside(){
  var c=$('il');c.textContent='';
  KEYS.forEach(function(k){
    var o=S.inside[k],req=(k==='claim'||k==='close');
    var card=el('div','bc'),top=el('div','row');top.style.marginBottom='8px';
    top.appendChild(el('b','',KN[k]));
    if(req){top.appendChild(el('span','tag','🔒 إجباري'))}
    else{
      var l=el('label','chk'),cb=document.createElement('input');cb.type='checkbox';cb.checked=!!o.on;
      cb.onchange=function(){o.on=this.checked;card.classList.toggle('off',!o.on)};
      l.appendChild(cb);l.appendChild(document.createTextNode(' تفعيل'));top.appendChild(l);
      card.classList.toggle('off',!o.on)}
    card.appendChild(top);
    var g=el('div','g2');
    g.appendChild(field('اسم الزر',o.label,80,function(v){o.label=v}));
    g.appendChild(field('😀',o.emoji,40,function(v){o.emoji=v}));
    card.appendChild(g);
    var sw=styleSel(o);sw.style.marginTop='8px';card.appendChild(sw);c.appendChild(card)});
}

/* ---------- 5: رسالة المعلومات ---------- */
$('info').value=S.info;$('info').oninput=function(){S.info=this.value};
$('orig').textContent=S.info_default;
function fallbackCopy(t){var a=document.createElement('textarea');a.value=t;document.body.appendChild(a);a.select();
  try{document.execCommand('copy');toast('✅ تم النسخ')}catch(x){toast('انسخه يدوياً')}a.remove()}
$('copyb').onclick=function(){var t=S.info_default;
  if(navigator.clipboard&&navigator.clipboard.writeText){navigator.clipboard.writeText(t).then(function(){toast('✅ تم النسخ')},function(){fallbackCopy(t)})}
  else fallbackCopy(t)};
$('resb').onclick=function(){S.info=S.info_default;$('info').value=S.info;toast('↩️ تم استرجاع الأصلي')};

/* ---------- 6: الرتب ---------- */
function renderRoles(){
  var c=$('rl');c.textContent='';
  if(!S.roles.length){c.appendChild(el('span','muted','ما فيه رتب في السيرفر'));return}
  S.roles.forEach(function(r){
    var l=el('label','chipc'),cb=document.createElement('input');cb.type='checkbox';cb.checked=S.support_roles.indexOf(r.id)>-1;
    cb.onchange=function(){var i=S.support_roles.indexOf(r.id);
      if(this.checked&&i<0)S.support_roles.push(r.id);
      if(!this.checked&&i>-1)S.support_roles.splice(i,1)};
    l.appendChild(cb);l.appendChild(el('span','',r.name));c.appendChild(l)});
}

/* ---------- الحفظ ---------- */
function payload(n){
  if(n===1)return {title:S.title,description:S.description,color:S.color};
  if(n===3)return {panel_buttons:S.panel_buttons};
  if(n===4)return {inside:S.inside};
  if(n===5)return {info:S.info};
  if(n===6)return {support_roles:S.support_roles};
}
function fullPayload(){return {title:S.title,description:S.description,color:S.color,panel_buttons:S.panel_buttons,inside:S.inside,info:S.info,support_roles:S.support_roles}}
document.querySelectorAll('[data-save]').forEach(function(b){
  b.onclick=function(){
    var n=+this.getAttribute('data-save');
    if(n===1&&!S.title.trim()){msg('err','اكتب اسم التكت أول.');return}
    if(n===3){
      if(!S.panel_buttons.length){msg('err','لازم تضيف زر واحد على الأقل.');return}
      for(var i=0;i<S.panel_buttons.length;i++){if(!S.panel_buttons[i].label.trim()){msg('err','الزر رقم '+(i+1)+' بدون اسم.');return}}}
    if(n===6&&!S.support_roles.length){msg('err','اختر رتبة إدارة واحدة على الأقل.');return}
    post(SAVE,payload(n)).then(function(r){
      if(r.ok){done[n]=true;go(n+1)}else{msg('err',r.error||'صار خطأ')}});
  }});

/* ---------- 7: المعاينة والتجربة ---------- */
var sim={screen:'panel',btn:null,ans:[],claimed:false};
function simReset(){sim={screen:'panel',btn:null,ans:[],claimed:false};simDraw()}
function rep(t){return t.split('{user}').join('@أنت').split('{type}').join(sim.btn?sim.btn.label:'-').split('{staff}').join(sim.claimed?'@أنت':'لم يتم الاستلام').split('{status}').join('مفتوحة').split('{time}').join('الآن')}
function pbtn(b,fn,dis){var s=el('span','pbn'+(dis?' dis':''),(b.emoji?b.emoji+' ':'')+b.label);s.style.background=COL[b.style]||COL.primary;if(fn&&!dis)s.onclick=fn;return s}
function simDraw(){
  var box=$('sim');box.textContent='';
  var dc=el('div','dc');
  if(sim.screen==='panel'){
    var bar=el('div','dcbar');bar.style.setProperty('--c',S.color);
    bar.appendChild(el('div','dct',S.title));bar.appendChild(el('div','dcd',S.description));
    if(S.image){var im=document.createElement('img');im.src=S.image;im.style.display='block';bar.appendChild(im)}
    dc.appendChild(bar);
    var row=el('div','pbrow');
    S.panel_buttons.forEach(function(b){row.appendChild(pbtn(b,function(){simOpen(b)}))});
    dc.appendChild(row);box.appendChild(dc);
    box.appendChild(el('div','muted','👆 اضغط على أي زر وجرّب فتح التذكرة'));
  }else{
    dc.appendChild(el('div','lbl','# ticket-0001'));
    dc.appendChild(el('div','dcd','@أنت @الإدارة'));
    var bar2=el('div','dcbar');bar2.style.setProperty('--c',S.color);bar2.style.marginTop='8px';
    bar2.appendChild(el('div','dct',S.title));
    bar2.appendChild(el('div','dcd',rep(S.info)));
    sim.ans.forEach(function(a){var f=el('div','');f.style.marginTop='8px';f.appendChild(el('b','',a[0]));f.appendChild(el('div','dcd',a[1]||'-'));bar2.appendChild(f)});
    dc.appendChild(bar2);
    var row2=el('div','pbrow');
    KEYS.forEach(function(k){var o=S.inside[k];if(k!=='claim'&&k!=='close'&&!o.on)return;
      row2.appendChild(pbtn(o,function(){simIn(k)},k==='claim'&&sim.claimed))});
    dc.appendChild(row2);box.appendChild(dc);
    var back=el('button','btn alt sm','↩️ رجوع للوحة');back.type='button';back.style.marginTop='10px';back.onclick=simReset;box.appendChild(back);
  }
}
function simOpen(b){
  var qs=b.survey.filter(function(q){return q.trim()});
  if(!qs.length){sim.btn=b;sim.ans=[];sim.claimed=false;sim.screen='ticket';simDraw();return}
  var sh=$('qsheet');sh.textContent='';sh.appendChild(el('h3','','📝 '+(b.label||'استبيان')));
  var ins=[];
  qs.forEach(function(q){sh.appendChild(el('label','',q));var t=document.createElement('textarea');t.rows=2;sh.appendChild(t);ins.push([q,t])});
  var ok=el('button','btn wide','إرسال');ok.type='button';ok.style.marginTop='12px';
  ok.onclick=function(){sim.btn=b;sim.ans=ins.map(function(p){return [p[0],p[1].value]});sim.claimed=false;sim.screen='ticket';$('qov').classList.remove('open');simDraw()};
  var cn=el('button','btn alt wide','إلغاء');cn.type='button';cn.style.marginTop='8px';cn.onclick=function(){$('qov').classList.remove('open')};
  sh.appendChild(ok);sh.appendChild(cn);$('qov').classList.add('open');
}
function simIn(k){
  if(k==='claim'){sim.claimed=true;simDraw();toast('✋ استلمت التذكرة (تجربة)')}
  else if(k==='close'){toast('🔒 تجربة: تنرسل نسخة للوق ولصاحب التذكرة وللإداري ثم تنحذف');simReset()}
  else if(k==='add')toast('➕ تجربة: تطلع قائمة تختار منها العضو');
  else if(k==='remove')toast('➖ تجربة: تطلع قائمة تختار منها العضو');
  else toast('🔔 تجربة: ينمنشن رتب الإدارة اللي حددتها');
}

/* ---------- الإرسال ---------- */
function fillSel(id,list,curv,empty){
  var s=$(id);s.textContent='';
  if(empty){var o=document.createElement('option');o.value='0';o.textContent=empty;s.appendChild(o)}
  list.forEach(function(x){var o=document.createElement('option');o.value=x.id;o.textContent=x.name;s.appendChild(o)});
  if(curv)s.value=curv;
}
fillSel('sel_ch',S.channels,'',null);
fillSel('sel_cat',S.categories,S.category_id,'بدون كاتيقوري');
fillSel('sel_log',S.channels,S.log_channel_id,'بدون لوق');
$('max_open').value=S.max_open;
$('sendb').onclick=function(){
  var ch=$('sel_ch').value;if(!ch){toast('اختر الروم أول');return}
  var b=this;b.disabled=true;
  post(SAVE,fullPayload()).then(function(r){
    if(!r.ok){msg('err',r.error);window.scrollTo(0,0);b.disabled=false;return}
    return post(SEND,{channel_id:ch,category_id:$('sel_cat').value,log_channel_id:$('sel_log').value,max_open:$('max_open').value}).then(function(r2){
      b.disabled=false;msg(r2.ok?'ok':'err',r2.ok?r2.message:r2.error);window.scrollTo(0,0)})});
};

renderBtns();renderInside();renderRoles();imgPrev();go(1);
})();
</script>
"""


# ====================== التطبيق ======================
def create_app(bot) -> FastAPI:
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    sess_purge()
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    app.state.bot = bot
    app.add_middleware(SessionMiddleware, secret_key=SESSION_SECRET,
                       same_site="lax", https_only=True, max_age=LIFE)

    def guard(request: Request, gid: int):
        sess = get_session(request)
        if not sess:
            return None, None, RedirectResponse("/")
        guild = request.app.state.bot.get_guild(gid)
        if str(gid) not in sess["guilds"] or guild is None:
            return sess, None, app_page(
                sess, "ممنوع", '<div class="card err">ما عندك صلاحية على هذا السيرفر.</div>'
                               '<a class="btn" href="/servers">رجوع</a>', 403)
        if sess.get("gid") != gid:
            sess["gid"] = gid
            remember(request, sess)
        return sess, guild, None

    def jguard(request: Request, gid: int):
        sess = get_session(request)
        if not sess:
            return None, None, jerr("انتهت الجلسة، سجّل دخول من جديد.", 401)
        guild = request.app.state.bot.get_guild(gid)
        if str(gid) not in sess["guilds"] or guild is None:
            return None, None, jerr("ما عندك صلاحية على هذا السيرفر.", 403)
        if not csrf_ok(sess, request.headers.get("x-csrf", "")):
            return None, None, jerr("انتهت الجلسة، حدّث الصفحة.", 403)
        return sess, guild, None

    # ---------- الصفحة الأولى ----------
    @app.get("/")
    async def home(request: Request):
        if get_session(request):
            return RedirectResponse("/servers")
        return HTMLResponse(LANDING, headers={"Cache-Control": "no-store"})

    # ---------- تسجيل الدخول ----------
    @app.get("/login")
    async def login(request: Request):
        if get_session(request):
            return RedirectResponse("/servers")
        state = secrets.token_urlsafe(24)
        request.session["state"] = state
        q = urlencode({"client_id": CLIENT_ID, "response_type": "code",
                       "redirect_uri": REDIRECT_URI, "scope": "identify guilds",
                       "state": state, "prompt": "none"})
        return RedirectResponse(f"https://discord.com/oauth2/authorize?{q}")

    @app.get("/callback")
    async def callback(request: Request, code: str = "", state: str = ""):
        expected = request.session.pop("state", None)
        if not code or not expected or not secrets.compare_digest(state.encode(), expected.encode()):
            return RedirectResponse("/")
        async with httpx.AsyncClient(timeout=10) as http:
            r = await http.post(f"{API}/oauth2/token", data={
                "client_id": CLIENT_ID, "client_secret": CLIENT_SECRET,
                "grant_type": "authorization_code", "code": code, "redirect_uri": REDIRECT_URI})
            if r.status_code != 200:
                return page("خطأ", '<div class="wrap"><div class="card err">فشل تسجيل الدخول، جرب مرة ثانية.</div>'
                                   '<a class="btn" href="/">رجوع</a></div>', 400)
            h = {"Authorization": f"Bearer {r.json()['access_token']}"}
            ur = await http.get(f"{API}/users/@me", headers=h)
            gr = await http.get(f"{API}/users/@me/guilds", headers=h)
        if ur.status_code != 200 or gr.status_code != 200:
            return RedirectResponse("/")
        u = ur.json()
        guilds = {g["id"]: {"name": g["name"], "icon": g.get("icon")} for g in gr.json()
                  if g.get("owner") or int(g.get("permissions", 0)) & 0x28}
        sid = secrets.token_urlsafe(32)
        sess = {"uid": int(u["id"]), "user": u.get("global_name") or u["username"],
                "avatar": avatar_url(u), "guilds": guilds,
                "csrf": secrets.token_urlsafe(24), "gid": None,
                "exp": time.time() + LIFE}
        SESSIONS[sid] = sess
        sess_save(sid, sess)
        request.session["sid"] = sid
        return RedirectResponse("/servers")

    @app.post("/logout")
    async def logout(request: Request, csrf: str = Form("")):
        sess = get_session(request)
        if sess and csrf_ok(sess, csrf):
            sid = request.session.pop("sid", "")
            SESSIONS.pop(sid, None)
            sess_delete(sid)
        return RedirectResponse("/", status_code=303)

    # ---------- اختيار السيرفر ----------
    @app.get("/servers")
    async def servers(request: Request):
        sess = get_session(request)
        if not sess:
            return RedirectResponse("/")
        bot = request.app.state.bot
        rows = ""
        for gid, g in sess["guilds"].items():
            if g["icon"]:
                img = f'<img class="gi" src="https://cdn.discordapp.com/icons/{gid}/{e(g["icon"])}.png?size=64" alt="">'
            else:
                img = f'<div class="gi ph">{e(g["name"][:1])}</div>'
            if bot.get_guild(int(gid)):
                act = f'<a class="btn sm" href="/g/{gid}">إدارة</a>'
            else:
                q = urlencode({"client_id": CLIENT_ID, "scope": "bot applications.commands",
                               "permissions": BOT_PERMS, "guild_id": gid,
                               "disable_guild_select": "true"})
                act = f'<a class="btn sm alt" href="https://discord.com/oauth2/authorize?{q}">إضافة البوت</a>'
            rows += f'<div class="card row g">{img}<b class="gn">{e(g["name"])}</b>{act}</div>'
        if not rows:
            rows = '<div class="card muted">ما لقيت سيرفرات تملك فيها صلاحية Manage Server.</div>'
        return app_page(sess, "السيرفرات",
                        '<div class="row"><h1>🌐 سيرفراتك</h1></div>'
                        f'<p class="muted">اختر السيرفر اللي تبي تديره</p>{rows}')

    # ---------- صفحة السيرفر: ثلاث مربعات ----------
    @app.get("/g/{gid}")
    async def guild_page(request: Request, gid: int):
        sess, guild, deny = guard(request, gid)
        if deny:
            return deny
        return app_page(sess, guild.name,
                        f'<div class="row"><h1>{e(guild.name)}</h1>'
                        '<a class="btn alt sm" href="/servers">رجوع</a></div>'
                        f'<div class="sh">الأقسام</div><div class="secs">{home_boxes(gid)}</div>')

    # ---------- صفحة التصنيف (أساسية / عادية / فرعية) ----------
    @app.get("/g/{gid}/c/{cat}")
    async def category_page(request: Request, gid: int, cat: str):
        if cat not in CATS:
            return RedirectResponse(f"/g/{gid}")
        sess, guild, deny = guard(request, gid)
        if deny:
            return deny
        icon, title = CATS[cat]
        return app_page(sess, title,
                        f'<div class="row"><h1>{icon} {title}</h1>'
                        f'<a class="btn alt sm" href="/g/{gid}">رجوع</a></div>'
                        f'<div class="secs">{category_cards(gid, cat)}</div>')

    # ---------- قسم التكتات ----------
    @app.get("/g/{gid}/tickets")
    async def tickets_edit(request: Request, gid: int):
        sess, guild, deny = guard(request, gid)
        if deny:
            return deny
        s = await request.app.state.bot.db.get_ticket_settings(gid)
        init = {
            "gid": str(gid), "csrf": sess["csrf"],
            "title": s["title"], "description": s["description"], "color": s["color"],
            "image": s["image"],
            "panel_buttons": s["panel_buttons"], "inside": s["inside"],
            "info": s["info"], "info_default": DEFAULT_TICKET["info"],
            "support_roles": [str(r) for r in s["support_roles"]],
            "max_open": s["max_open"],
            "category_id": str(s["category_id"]), "log_channel_id": str(s["log_channel_id"]),
            "roles": [{"id": str(r.id), "name": r.name}
                      for r in reversed(guild.roles) if not r.is_default() and not r.managed][:80],
            "channels": [{"id": str(c.id), "name": f"# {c.name}"} for c in guild.text_channels][:100],
            "categories": [{"id": str(c.id), "name": c.name} for c in guild.categories][:100],
        }
        body = fill(EDITOR, GNAME=e(guild.name), GID=str(gid), INIT=json_for_script(init))
        return app_page(sess, "التكتات", body)

    @app.post("/api/{gid}/tickets/save")
    async def tickets_save(request: Request, gid: int):
        sess, guild, deny = jguard(request, gid)
        if deny:
            return deny
        data = await read_json(request)
        if data is None:
            return jerr("بيانات غير صحيحة.")
        db = request.app.state.bot.db
        old = await db.get_ticket_settings(gid)
        new, err = sanitize(old, data, guild)
        if err:
            return jerr(err)
        await db.set_ticket_settings(gid, new)
        return JSONResponse({"ok": True})

    @app.post("/api/{gid}/tickets/image")
    async def tickets_image(request: Request, gid: int,
                            image_url: str = Form(""), remove_image: str = Form(""),
                            image_file: UploadFile | None = File(None)):
        sess, guild, deny = jguard(request, gid)
        if deny:
            return deny
        db = request.app.state.bot.db
        old = await db.get_ticket_settings(gid)
        try:
            image = await handle_image(old["image"], image_url, bool(remove_image), image_file)
        except ValueError as ex:
            return jerr(str(ex))
        old["image"] = image
        await db.set_ticket_settings(gid, old)
        return JSONResponse({"ok": True, "image": image})

    @app.post("/api/{gid}/tickets/send")
    async def tickets_send(request: Request, gid: int):
        sess, guild, deny = jguard(request, gid)
        if deny:
            return deny
        d = await read_json(request)
        if d is None:
            return jerr("بيانات غير صحيحة.")
        ch_id = str(d.get("channel_id", ""))
        channel = guild.get_channel(int(ch_id)) if ch_id.isdigit() else None
        if not isinstance(channel, discord.TextChannel):
            return jerr("اختر روم نصي صحيح.")

        def pick(v, valid):
            v = str(v)
            return int(v) if v.isdigit() and int(v) in valid else 0

        db = request.app.state.bot.db
        s = await db.get_ticket_settings(gid)
        if not s["support_roles"]:
            return jerr("حدد رتب الإدارة أول (القسم 6).")
        s["category_id"] = pick(d.get("category_id"), {c.id for c in guild.categories})
        s["log_channel_id"] = pick(d.get("log_channel_id"), {c.id for c in guild.text_channels})
        mo = str(d.get("max_open", "1"))
        s["max_open"] = max(1, min(5, int(mo) if mo.isdigit() else 1))
        await db.set_ticket_settings(gid, s)

        cog = request.app.state.bot.get_cog("Tickets")
        if cog is None:
            return jerr("ملف cogs/tickets.py غير مرفوع أو ما اشتغل.")
        err = await cog.send_panel(channel, s)
        if err:
            return jerr(err)
        return JSONResponse({"ok": True, "message": f"✅ تم إرسال التكت في #{channel.name}"})

    # ---------- سيرفري: معلومات السيرفر ----------
    @app.get("/server")
    async def my_server(request: Request):
        sess = get_session(request)
        if not sess:
            return RedirectResponse("/")
        gid = sess.get("gid")
        if not gid:
            return RedirectResponse("/servers")
        sess, guild, deny = guard(request, gid)
        if deny:
            return deny

        total = guild.member_count or len(guild.members)
        bots = sum(1 for m in guild.members if m.bot)
        humans = max(total - bots, 0)
        owner = guild.owner or guild.get_member(guild.owner_id)
        owner_name = owner.display_name if owner else str(guild.owner_id)
        created = guild.created_at.strftime("%Y-%m-%d")
        if guild.icon:
            icon = f'<img src="{e(guild.icon.with_size(128).url)}" alt="">'
        else:
            icon = f'<div class="ph">{e(guild.name[:1])}</div>'

        def kv(k, v):
            return f'<div class="kv"><span>{k}</span><b>{e(str(v))}</b></div>'

        info = (kv("👑 المالك", owner_name) + kv("📅 تاريخ الإنشاء", created)
                + kv("💬 الرومات النصية", len(guild.text_channels))
                + kv("🔊 الرومات الصوتية", len(guild.voice_channels))
                + kv("📁 الكاتيقوريات", len(guild.categories))
                + kv("🚀 البوستات", f"{guild.premium_subscription_count or 0} (مستوى {guild.premium_tier})")
                + kv("😀 الإيموجيات", len(guild.emojis))
                + kv("🆔 آيدي السيرفر", guild.id))
        body = (f'<div class="row"><h1>🏰 سيرفري</h1><a class="btn alt sm" href="/g/{gid}">رجوع</a></div>'
                f'<div class="card srv">{icon}<div><b>{e(guild.name)}</b></div></div>'
                f'<div class="grid2">'
                f'<div class="card sc"><b>{humans}</b><span>👤 الأعضاء</span></div>'
                f'<div class="card sc"><b>{bots}</b><span>🤖 البوتات</span></div>'
                f'<div class="card sc"><b>{total}</b><span>👥 الإجمالي</span></div>'
                f'<div class="card sc"><b>{len(guild.roles)}</b><span>🎭 الرتب</span></div></div>'
                f'<div class="sh">معلومات عامة</div><div class="card">{info}</div>')
        return app_page(sess, "سيرفري", body)

    # ---------- الصور المرفوعة ----------
    @app.get("/uploads/{name}")
    async def uploads(name: str):
        if not re.fullmatch(r"[a-f0-9]{32}\.(png|jpg|gif|webp)", name):
            return Response(status_code=404)
        p = UPLOAD_DIR / name
        if not p.is_file():
            return Response(status_code=404)
        return FileResponse(p, headers={"X-Content-Type-Options": "nosniff",
                                        "Cache-Control": "public, max-age=86400"})

    return app
