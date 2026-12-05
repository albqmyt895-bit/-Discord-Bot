import html
import os
import re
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

SESSIONS: dict[str, dict] = {}
e = html.escape

CSS = """
*{box-sizing:border-box}
body{margin:0;font-family:system-ui,sans-serif;background:#0f1117;color:#e6e8ee}
.wrap{max-width:640px;margin:0 auto;padding:20px}
h1{font-size:22px;margin:0 0 16px}
.card{background:#181b25;border:1px solid #262b3a;border-radius:14px;padding:16px;margin-bottom:12px}
a.btn,button{display:inline-block;background:#5865f2;color:#fff;border:0;border-radius:10px;
padding:10px 18px;font-size:15px;text-decoration:none;cursor:pointer}
a.alt{background:#262b3a}
label{display:block;margin:12px 0 4px;color:#a9afc0;font-size:14px}
input,textarea{width:100%;background:#0f1117;color:#e6e8ee;border:1px solid #262b3a;
border-radius:10px;padding:10px;font-size:15px;font-family:inherit}
input[type=color]{height:44px;padding:4px}
.row{display:flex;justify-content:space-between;align-items:center;gap:10px}
.ok{background:#1d3b2a;border-color:#2c6b45}
.err{background:#3b1d1d;border-color:#6b2c2c}
.embed{border-inline-start:5px solid var(--c);background:#1e2230;border-radius:8px;padding:12px;margin-top:8px}
.embed img{max-width:100%;border-radius:8px;margin-top:8px}
.muted{color:#a9afc0;font-size:14px}
"""


def page(title: str, body: str, status: int = 200) -> HTMLResponse:
    doc = (
        '<!doctype html><html lang="ar" dir="rtl"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        f"<title>{e(title)}</title><style>{CSS}</style></head>"
        f'<body><div class="wrap">{body}</div></body></html>'
    )
    return HTMLResponse(doc, status_code=status)


def get_session(request: Request) -> dict | None:
    return SESSIONS.get(request.session.get("sid", ""))


def create_app(bot) -> FastAPI:
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    app.state.bot = bot
    app.add_middleware(
        SessionMiddleware, secret_key=SESSION_SECRET,
        same_site="lax", https_only=True, max_age=86400,
    )

    # ---------- الرئيسية وتسجيل الدخول ----------
    @app.get("/")
    async def home(request: Request):
        if get_session(request):
            return RedirectResponse("/dashboard")
        return page("لوحة التحكم", """
            <h1>🤖 لوحة تحكم البوت</h1>
            <div class="card">
              <p>سجّل دخولك بحساب Discord لإدارة إعدادات سيرفراتك.</p>
              <a class="btn" href="/login">تسجيل الدخول بـ Discord</a>
            </div>""")

    @app.get("/login")
    async def login(request: Request):
        state = secrets.token_urlsafe(24)
        request.session["state"] = state
        q = urlencode({
            "client_id": CLIENT_ID, "response_type": "code",
            "redirect_uri": REDIRECT_URI, "scope": "identify guilds",
            "state": state, "prompt": "none",
        })
        return RedirectResponse(f"https://discord.com/oauth2/authorize?{q}")

    @app.get("/callback")
    async def callback(request: Request, code: str = "", state: str = ""):
        expected = request.session.pop("state", None)
        if not code or not expected or not secrets.compare_digest(state, expected):
            return RedirectResponse("/")
        async with httpx.AsyncClient(timeout=10) as http:
            r = await http.post(f"{API}/oauth2/token", data={
                "client_id": CLIENT_ID, "client_secret": CLIENT_SECRET,
                "grant_type": "authorization_code", "code": code,
                "redirect_uri": REDIRECT_URI,
            })
            if r.status_code != 200:
                return page("خطأ", '<div class="card err">فشل تسجيل الدخول، جرب مرة ثانية.</div>'
                                   '<a class="btn" href="/">رجوع</a>', 400)
            h = {"Authorization": f"Bearer {r.json()['access_token']}"}
            ur = await http.get(f"{API}/users/@me", headers=h)
            gr = await http.get(f"{API}/users/@me/guilds", headers=h)
        if ur.status_code != 200 or gr.status_code != 200:
            return RedirectResponse("/")

        # نحتفظ فقط بالسيرفرات اللي المستخدم أدمن أو يملك Manage Server
        guilds = {
            g["id"]: g["name"] for g in gr.json()
            if g.get("owner") or int(g.get("permissions", 0)) & 0x28
        }
        sid = secrets.token_urlsafe(32)
        SESSIONS[sid] = {
            "user": ur.json().get("global_name") or ur.json()["username"],
            "guilds": guilds,
            "csrf": secrets.token_urlsafe(24),
        }
        request.session["sid"] = sid
        return RedirectResponse("/dashboard")

    @app.get("/logout")
    async def logout(request: Request):
        SESSIONS.pop(request.session.pop("sid", ""), None)
        return RedirectResponse("/")

    # ---------- قائمة السيرفرات ----------
    @app.get("/dashboard")
    async def dashboard(request: Request):
        sess = get_session(request)
        if not sess:
            return RedirectResponse("/")
        rows = ""
        for gid, name in sess["guilds"].items():
            if request.app.state.bot.get_guild(int(gid)):
                action = f'<a class="btn" href="/guild/{gid}">إعدادات</a>'
            else:
                q = urlencode({"client_id": CLIENT_ID, "scope": "bot applications.commands",
                               "guild_id": gid, "disable_guild_select": "true"})
                action = f'<a class="btn alt" href="https://discord.com/oauth2/authorize?{q}">إضافة البوت</a>'
            rows += f'<div class="card row"><b>{e(name)}</b>{action}</div>'
        if not rows:
            rows = '<div class="card muted">ما لقيت سيرفرات تملك فيها صلاحية Manage Server.</div>'
        return page("سيرفراتك", f"""
            <div class="row"><h1>سيرفراتك</h1>
            <a class="btn alt" href="/logout">خروج</a></div>
            <p class="muted">أهلاً {e(sess['user'])}</p>{rows}""")

    # ---------- إعدادات التذاكر ----------
    def guard(request: Request, gid: int):
        sess = get_session(request)
        if not sess:
            return None, RedirectResponse("/")
        if str(gid) not in sess["guilds"] or not request.app.state.bot.get_guild(gid):
            return None, page("ممنوع", '<div class="card err">ما عندك صلاحية على هذا السيرفر.</div>'
                                       '<a class="btn" href="/dashboard">رجوع</a>', 403)
        return sess, None

    @app.get("/guild/{gid}")
    async def guild_page(request: Request, gid: int, saved: int = 0):
        sess, deny = guard(request, gid)
        if deny:
            return deny
        cfg = await request.app.state.bot.db.get_config("ticket_config", gid)
        color = f"#{cfg['color']:06x}"
        notice = '<div class="card ok">✅ تم الحفظ</div>' if saved else ""
        img = f'<img src="{e(cfg["image_url"])}" alt="">' if cfg["image_url"] else ""
        return page("إعدادات التذاكر", f"""
            <div class="row"><h1>🎫 {e(sess['guilds'][str(gid)])}</h1>
            <a class="btn alt" href="/dashboard">رجوع</a></div>{notice}
            <div class="card"><b>معاينة</b>
              <div class="embed" style="--c:{color}">
                <b>{e(cfg['title'])}</b><div>{e(cfg['description'])}</div>{img}
              </div></div>
            <form class="card" method="post">
              <input type="hidden" name="csrf" value="{e(sess['csrf'])}">
              <label>العنوان</label>
              <input name="title" maxlength="80" value="{e(cfg['title'])}" required>
              <label>الوصف</label>
              <textarea name="description" rows="3" maxlength="1000">{e(cfg['description'])}</textarea>
              <label>اللون</label>
              <input type="color" name="color" value="{color}">
              <label>رابط الصورة (https)</label>
              <input name="image_url" maxlength="500" value="{e(cfg['image_url'] or '')}"
                     placeholder="https://...">
              <label>نص الزر</label>
              <input name="button_label" maxlength="80" value="{e(cfg['button_label'])}" required>
              <br><br><button type="submit">حفظ</button>
            </form>""")

    @app.post("/guild/{gid}")
    async def guild_save(
        request: Request, gid: int,
        csrf: str = Form(""), title: str = Form(""), description: str = Form(""),
        color: str = Form("#5865F2"), image_url: str = Form(""),
        button_label: str = Form(""),
    ):
        sess, deny = guard(request, gid)
        if deny:
            return deny
        if not secrets.compare_digest(csrf, sess["csrf"]):
            return page("خطأ", '<div class="card err">انتهت الجلسة، حدّث الصفحة.</div>', 400)

        title, description = title.strip()[:80], description.strip()[:1000]
        button_label, image_url = button_label.strip()[:80], image_url.strip()
        if not title or not button_label:
            return page("خطأ", '<div class="card err">العنوان ونص الزر مطلوبين.</div>'
                               f'<a class="btn" href="/guild/{gid}">رجوع</a>', 400)
        if not re.fullmatch(r"#[0-9a-fA-F]{6}", color):
            color = "#5865F2"
        if image_url and (not image_url.startswith("https://") or len(image_url) > 500):
            return page("خطأ", '<div class="card err">رابط الصورة لازم يبدأ بـ https://</div>'
                               f'<a class="btn" href="/guild/{gid}">رجوع</a>', 400)

        await request.app.state.bot.db.set_config(
            "ticket_config", gid, title=title, description=description,
            color=int(color[1:], 16), image_url=image_url or None,
            button_label=button_label)
        return RedirectResponse(f"/guild/{gid}?saved=1", status_code=303)

    return app
