import html
import os
import secrets
from urllib.parse import urlencode

import httpx
from fastapi import FastAPI, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from starlette.middleware.sessions import SessionMiddleware

API = "https://discord.com/api/v10"
CLIENT_ID = os.getenv("CLIENT_ID")
CLIENT_SECRET = os.getenv("CLIENT_SECRET")
BASE_URL = (os.getenv("BASE_URL") or "").rstrip("/")
SESSION_SECRET = os.getenv("SESSION_SECRET") or secrets.token_hex(32)
REDIRECT_URI = f"{BASE_URL}/callback"
BOT_PERMS = 8  # Administrator

SESSIONS: dict[str, dict] = {}
e = html.escape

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

CSS = """
@import url('https://fonts.googleapis.com/css2?family=Cairo:wght@400;600;700;800;900&display=swap');
*{box-sizing:border-box;-webkit-tap-highlight-color:transparent}
body{margin:0;font-family:'Cairo',system-ui,sans-serif;color:#f3ead7;min-height:100vh;background:radial-gradient(ellipse at 50% 0,#5d071a66,transparent 50%),radial-gradient(ellipse at 10% 100%,#8b102333,transparent 45%),#080808;background-attachment:fixed}
a{color:inherit;text-decoration:none}
h1{font-size:22px;margin:0;color:#e8cf9a}
h3{margin:0 0 8px;font-size:17px;color:#e8cf9a}
.wrap{max-width:720px;margin:0 auto;padding:18px 16px 70px}
.row{display:flex;justify-content:space-between;align-items:center;gap:10px;margin-bottom:14px}
.muted{color:#b8a98e;font-size:13px}
.lbl{font-weight:800;color:#e8cf9a;font-size:18px;margin:6px 0 10px}
.btn{display:inline-block;background:linear-gradient(110deg,#7c0b20,#3b0711);color:#fff;border:1px solid #d9b66f;border-radius:12px;padding:13px 22px;font:inherit;font-weight:800;cursor:pointer;text-align:center;box-shadow:0 0 24px #9b102633}
.btn.alt{background:#ffffff0a;color:#e8cf9a;border:1px solid #c8a45d55;box-shadow:none}
.btn.sm{padding:9px 15px;font-size:14px}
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
.card{background:linear-gradient(145deg,#ffffff0b,#ffffff03);border:1px solid #c8a45d33;border-radius:18px;padding:16px;margin-bottom:14px}
.card.err{background:#2a0508;border-color:#a30d26}
.card.empty{text-align:center;color:#b8a98e;padding:36px 16px;border-style:dashed}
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
"""

MENU_JS = ("<script>(function(){var b=document.getElementById('hb'),m=document.getElementById('menu'),"
           "l=document.getElementById('lo'),f=document.getElementById('lof');"
           "b.onclick=function(v){v.stopPropagation();m.classList.toggle('open');f.style.display='none'};"
           "l.onclick=function(v){v.stopPropagation();f.style.display=f.style.display==='block'?'none':'block'};"
           "document.addEventListener('click',function(v){if(!m.contains(v.target)){m.classList.remove('open');f.style.display='none'}})})();</script>")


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
           f'<a href="/server"><span>🏰 سيرفري</span></a>'
           f'<button type="button" id="lo"><span>🚪 تسجيل الخروج</span></button>'
           f'<form method="post" action="/logout" id="lof" style="display:none">'
           f'<input type="hidden" name="csrf" value="{e(sess["csrf"])}">'
           f'<button type="submit" class="cf">⚠️ متأكد من تسجيل الخروج</button></form></nav>')
    return page(title, f'{top}<main class="wrap">{body}</main>{MENU_JS}', status)


def get_session(request: Request) -> dict | None:
    return SESSIONS.get(request.session.get("sid", ""))


def csrf_ok(sess: dict, token: str) -> bool:
    return secrets.compare_digest(token.encode(), sess["csrf"].encode())


def avatar_url(u: dict) -> str:
    if u.get("avatar"):
        ext = "gif" if u["avatar"].startswith("a_") else "png"
        return f"https://cdn.discordapp.com/avatars/{u['id']}/{u['avatar']}.{ext}?size=256"
    return f"https://cdn.discordapp.com/embed/avatars/{(int(u['id']) >> 22) % 6}.png"


def create_app(bot) -> FastAPI:
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    app.state.bot = bot
    app.add_middleware(SessionMiddleware, secret_key=SESSION_SECRET,
                       same_site="lax", https_only=True, max_age=86400)

    def guard(request: Request, gid: int):
        sess = get_session(request)
        if not sess:
            return None, None, RedirectResponse("/")
        guild = request.app.state.bot.get_guild(gid)
        if str(gid) not in sess["guilds"] or guild is None:
            return sess, None, app_page(
                sess, "ممنوع", '<div class="card err">ما عندك صلاحية على هذا السيرفر.</div>'
                               '<a class="btn" href="/servers">رجوع</a>', 403)
        sess["gid"] = gid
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
        SESSIONS[sid] = {"uid": int(u["id"]), "user": u.get("global_name") or u["username"],
                         "avatar": avatar_url(u), "guilds": guilds,
                         "csrf": secrets.token_urlsafe(24), "gid": None}
        request.session["sid"] = sid
        return RedirectResponse("/servers")

    @app.post("/logout")
    async def logout(request: Request, csrf: str = Form("")):
        sess = get_session(request)
        if sess and csrf_ok(sess, csrf):
            SESSIONS.pop(request.session.pop("sid", ""), None)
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

    # ---------- صفحة السيرفر: الأقسام ----------
    @app.get("/g/{gid}")
    async def guild_page(request: Request, gid: int):
        sess, guild, deny = guard(request, gid)
        if deny:
            return deny
        return app_page(sess, guild.name,
                        f'<div class="row"><h1>{e(guild.name)}</h1>'
                        '<a class="btn alt sm" href="/servers">رجوع</a></div>'
                        '<div class="lbl">الأقسام</div>'
                        '<div class="card empty">📭 ما فيه أقسام للحين</div>')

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
                f'<div class="lbl">معلومات عامة</div><div class="card">{info}</div>')
        return app_page(sess, "سيرفري", body)

    return app
