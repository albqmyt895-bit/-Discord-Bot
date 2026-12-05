import html
import json
import os
import re
import secrets
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlencode

import discord
import httpx
from fastapi import FastAPI, File, Form, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse, Response
from starlette.middleware.sessions import SessionMiddleware

API = "https://discord.com/api/v10"
CLIENT_ID = os.getenv("CLIENT_ID")
CLIENT_SECRET = os.getenv("CLIENT_SECRET")
BASE_URL = (os.getenv("BASE_URL") or "").rstrip("/")
SESSION_SECRET = os.getenv("SESSION_SECRET") or secrets.token_hex(32)
REDIRECT_URI = f"{BASE_URL}/callback"
BOT_PERMS = 125968  # قنوات + رسائل + Embed + ملفات + سجل

UPLOAD_DIR = Path("data/uploads")
MAX_IMG = 8 * 1024 * 1024

SESSIONS: dict[str, dict] = {}
e = html.escape

STYLES = {"primary", "secondary", "success", "danger"}
EMOJI_RE = re.compile(
    r"[\U0001F000-\U0001FAFF\u2190-\u21FF\u2300-\u23FF\u2460-\u27BF"
    r"\u2900-\u297F\u2B00-\u2BFF\u3030\u303D\u3297\u3299\u00A9\u00AE"
    r"\u200D\uFE0F\u20E3]{1,8}")
CUSTOM_EMOJI_RE = re.compile(r"<a?:\w{2,32}:\d{15,25}>")
HEX_RE = re.compile(r"#[0-9a-fA-F]{6}")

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
:root {
  --red:#a30d26;
  --gold:#c8a45d;
  --black:#080808;
}
*{box-sizing:border-box;margin:0;padding:0}
body{
  font-family:'Cairo',sans-serif;
  background:var(--black);
  color:#fff;
  min-height:100vh;
  overflow-x:hidden;
}
body:before{
  content:"";
  position:fixed;inset:0;z-index:-2;
  background:
  radial-gradient(ellipse at 50% 35%,#5d071a55,transparent 48%),
  radial-gradient(ellipse at 10% 90%,#8b102322,transparent 40%),
  linear-gradient(145deg,#090909,#10090b 55%,#050505);
}
body:after{
  content:"";position:fixed;inset:0;z-index:-1;
  opacity:.12;pointer-events:none;
  background-image:linear-gradient(#ffffff12 1px,transparent 1px),
  linear-gradient(90deg,#ffffff12 1px,transparent 1px);
  background-size:55px 55px;
}
header{
  width:min(1150px,92%);
  margin:25px auto;
  padding:15px 22px;
  border:1px solid #c8a45d38;
  border-radius:16px;
  background:#ffffff08;
  backdrop-filter:blur(18px);
  display:flex;align-items:center;justify-content:space-between;
}
.logo{
  font-size:25px;font-weight:900;letter-spacing:4px;
  color:var(--gold);
  text-shadow:0 0 22px #c8a45d55;
}
.status{
  color:#b8a98e;font-size:12px;
  display:flex;align-items:center;gap:9px;
}
.dot{
  width:7px;height:7px;border-radius:50%;
  background:#c8a45d;box-shadow:0 0 12px #c8a45d;
}
.hero{
  width:min(1000px,92%);
  margin:85px auto 70px;
  text-align:center;
  animation:appear 1.1s ease both;
}
.emblem{
  width:100px;height:100px;margin:0 auto 27px;
  border:1px solid #c8a45d99;
  transform:rotate(45deg);
  display:grid;place-items:center;
  box-shadow:0 0 45px #9b102633,inset 0 0 25px #c8a45d15;
  background:linear-gradient(135deg,#310712,#0b0809);
}
.emblem span{
  transform:rotate(-45deg);
  color:var(--gold);font-size:39px;font-weight:900;
}
.overline{
  color:var(--gold);font-size:12px;
  letter-spacing:5px;font-weight:700;
  margin-bottom:15px;
}
h1{
  font-size:clamp(48px,10vw,100px);
  font-weight:900;letter-spacing:8px;
  line-height:1.25;
  background:linear-gradient(110deg,#fff2cf,#c8a45d 42%,#fff0c4 65%,#9d6b30);
  -webkit-background-clip:text;background-clip:text;color:transparent;
  filter:drop-shadow(0 8px 30px #c8a45d22);
}
.line{
  width:130px;height:1px;margin:24px auto;
  background:linear-gradient(90deg,transparent,var(--gold),transparent);
}
.description{
  color:#bcb4b2;font-size:15px;line-height:2.2;
  max-width:600px;margin:0 auto;
}
.login{
  display:inline-flex;align-items:center;justify-content:center;
  gap:12px;margin-top:35px;padding:15px 35px;
  border:1px solid #d9b66f;
  border-radius:9px;
  background:linear-gradient(110deg,#7c0b20,#3b0711);
  color:#fff;text-decoration:none;font-weight:800;
  font-family:inherit;font-size:14px;
  box-shadow:0 0 30px #9b102633,inset 0 1px #ffffff25;
  transition:.3s;
}
.login:hover{
  transform:translateY(-4px);
  box-shadow:0 10px 40px #b0183b55;
  background:linear-gradient(110deg,#a20e2b,#570817);
}
.login svg{width:21px;height:21px;fill:white}
.note{margin-top:14px;color:#716a66;font-size:11px}
.features{
  width:min(950px,92%);margin:0 auto 75px;
  display:grid;grid-template-columns:repeat(3,1fr);gap:16px;
}
.feature{
  padding:27px 18px;text-align:center;
  border:1px solid #c8a45d28;
  background:linear-gradient(145deg,#ffffff0b,#ffffff03);
  border-radius:14px;backdrop-filter:blur(12px);
  transition:.3s;
}
.feature:hover{
  border-color:#c8a45d88;
  transform:translateY(-5px);
  background:#8c102018;
}
.feature .symbol{font-size:25px;color:var(--gold);margin-bottom:12px}
.feature h3{font-size:15px;margin-bottom:8px;color:#eee0c3}
.feature p{font-size:12px;color:#938b87;line-height:2}
footer{
  border-top:1px solid #ffffff12;
  padding:22px;text-align:center;
  color:#69615d;font-size:11px;letter-spacing:1px;
}
footer span{color:var(--gold)}
@keyframes appear{
  from{opacity:0;transform:translateY(25px)}
  to{opacity:1;transform:translateY(0)}
}
@media(max-width:650px){
  .hero{margin:70px auto 55px}
  .features{grid-template-columns:1fr;max-width:390px}
  header{margin-top:14px}
  .status{font-size:10px}
  h1{letter-spacing:4px}
}
</style>
</head>
<body>

<header>
  <div class="logo">OITSHR</div>
  <div class="status"><span class="dot"></span> عالم OITSHR الرسمي</div>
</header>

<main>
  <section class="hero">
    <div class="emblem"><span>O</span></div>
    <div class="overline">THE ROYAL EXPERIENCE</div>
    <h1>OITSHR</h1>
    <div class="line"></div>
    <p class="description">
      السلام عليكم في بوتي المتواضع، فيه تقريباً كل الأوامر الحلوة،
      وبس إن شاء الله يفيدكم.
      <br>
      عالم مختلف، تجربة استثنائية، وفخامة تليق بك.
    </p>

    <a class="login" href="/login">
      <svg viewBox="0 0 24 24"><path d="M19.7 5.3a19.8 19.8 0 0 0-4.9-1.5l-.6 1.2a18 18 0 0 0-5.4 0l-.6-1.2a19.8 19.8 0 0 0-4.9 1.5C.2 9.1-.6 12.8-.2 16.4a20 20 0 0 0 6 3l1.3-2.1-2-1a13 13 0 0 0 .5-.4 14 14 0 0 0 12.8 0l.5.4-2 1 1.3 2.1a20 20 0 0 0 6-3c.5-4.2-.8-7.8-4.5-11.1ZM8.5 14.5c-1 0-1.8-.9-1.8-2s.8-2 1.8-2 1.8.9 1.8 2-.8 2-1.8 2Zm7 0c-1 0-1.8-.9-1.8-2s.8-2 1.8-2 1.8.9 1.8 2-.8 2-1.8 2Z"/></svg>
      تسجيل الدخول عبر Discord
    </a>
    <p class="note">بوابتك إلى تجربة OITSHR</p>
  </section>

  <section class="features">
    <div class="feature">
      <div class="symbol">♛</div>
      <h3>الأوامر</h3>
      <p>مجموعة من الأوامر المميزة لتجربة أفضل.</p>
    </div>
    <div class="feature">
      <div class="symbol">✧</div>
      <h3>الحماية</h3>
      <p>تجربة منظمة واهتمام بسلامة مجتمعك.</p>
    </div>
    <div class="feature">
      <div class="symbol">◇</div>
      <h3>التفاعل</h3>
      <p>أدوات تفاعلية تضيف لمجتمعك طابعاً مختلفاً.</p>
    </div>
  </section>
</main>

<footer>
  <span>OITSHR</span> — THE ROYAL EXPERIENCE
  <br>ALL RIGHTS RESERVED © 2026
</footer>

</body>
</html>
'''

# ====================== تصميم باقي الصفحات (أسود + ذهبي + أحمر ملكي) ======================
CSS = """
@import url('https://fonts.googleapis.com/css2?family=Cairo:wght@400;600;700;800;900&display=swap');
*{box-sizing:border-box;-webkit-tap-highlight-color:transparent}
html{scroll-behavior:smooth}
body{margin:0;font-family:'Cairo',system-ui,sans-serif;color:#f3ead7;min-height:100vh;
background:radial-gradient(ellipse at 50% 0,#5d071a66,transparent 50%),radial-gradient(ellipse at 10% 100%,#8b102333,transparent 45%),#080808;background-attachment:fixed}
a{color:inherit;text-decoration:none}
h1{font-size:22px;margin:0;color:#e8cf9a}
h3{margin:0 0 8px;font-size:17px;color:#e8cf9a}
.wrap{max-width:720px;margin:0 auto;padding:18px 16px 70px}
.row{display:flex;justify-content:space-between;align-items:center;gap:10px;margin-bottom:14px}
.muted{color:#b8a98e;font-size:13px}
.center{display:flex;justify-content:center;padding:56px 18px}
.btn{display:inline-block;background:linear-gradient(110deg,#7c0b20,#3b0711);color:#fff;border:1px solid #d9b66f;border-radius:12px;padding:13px 22px;font:inherit;font-weight:800;cursor:pointer;text-align:center;box-shadow:0 0 24px #9b102633}
.btn.alt{background:#ffffff0a;color:#e8cf9a;border:1px solid #c8a45d55;box-shadow:none}
.btn.sm{padding:9px 15px;font-size:14px}
.btn.out{background:#1a0508;color:#e8cf9a;border:1px solid #c8a45d55;width:100%;padding:15px;box-shadow:none}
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
.menu a{display:flex;align-items:center;justify-content:space-between;padding:16px 18px;border-top:1px solid #c8a45d1f;font-size:17px}
.menu a:active{background:#a30d2633}
.tag{font-size:11px;background:#c8a45d22;color:#c8a45d;border:1px solid #c8a45d55;padding:3px 10px;border-radius:20px;font-weight:800}
.card{background:linear-gradient(145deg,#ffffff0b,#ffffff03);border:1px solid #c8a45d33;border-radius:18px;padding:16px;margin-bottom:14px}
.card.ok{background:#12351f;border-color:#2c6b45}
.card.err{background:#2a0508;border-color:#a30d26}
label{display:block;margin:14px 0 6px;color:#d9c28f;font-size:14px}
input,textarea,select{width:100%;background:#0b0607;color:#fff;border:1px solid #c8a45d3d;border-radius:12px;padding:12px;font:inherit}
input[type=color]{height:48px;padding:4px}
input[type=checkbox]{width:auto}
.imgrow{display:flex;gap:10px;align-items:center;flex-wrap:wrap;margin-bottom:10px}
.chk{display:flex;gap:6px;align-items:center;margin:0}
.gi{width:46px;height:46px;border-radius:50%;object-fit:cover}
.gi.ph{background:#c8a45d;color:#080808;display:flex;align-items:center;justify-content:center;font-weight:800;font-size:20px}
.g{margin-bottom:12px}.g .gn{flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.dc{background:#313338;color:#dbdee1;border-radius:10px;padding:12px;margin-top:8px}
.dcbar{border-inline-start:5px solid var(--c,#b3121b);background:#2b2d31;border-radius:6px;padding:12px}
.dct{font-weight:700;color:#fff;margin-bottom:6px}
.dcd{font-size:14px;white-space:pre-wrap}
.dcbar img{max-width:100%;border-radius:8px;margin-top:10px;display:none}
.pbrow{display:flex;flex-wrap:wrap;gap:6px;margin-top:8px}
.pbn{padding:8px 14px;border-radius:6px;font-size:14px;font-weight:600;color:#fff}
.lbl{font-weight:800;color:#e8cf9a}.lbl.s{margin-top:14px;font-size:13px;color:#d9c28f}
.it{display:flex;align-items:center;gap:10px;background:#140a0d;border:1px solid #c8a45d1f;border-radius:12px;padding:9px 12px;margin-top:8px}
.it small{color:#b8a98e;margin-inline-start:auto}
.it input{border:0;background:transparent;padding:4px}
.dot{width:12px;height:12px;border-radius:50%;flex:none}
.x{border:0;background:#ffffff14;color:#e8cf9a;border-radius:8px;width:30px;height:30px;cursor:pointer;margin-inline-start:auto}
.it small + .x{margin-inline-start:0}
.chips{display:flex;flex-wrap:wrap;gap:8px}
.chipc{margin:0}.chipc input{display:none}
.chipc span{display:block;padding:8px 14px;border-radius:20px;background:#140a0d;border:1px solid #c8a45d33;font-size:14px}
.chipc input:checked + span{background:#c8a45d;color:#080808;font-weight:800}
.sep{height:1px;background:#c8a45d2b;margin:18px 0}
.ov{position:fixed;inset:0;background:rgba(0,0,0,.7);display:none;align-items:flex-end;z-index:100}
.ov.open{display:flex}
.sheet{background:#0f0809;border-top:1px solid #c8a45d55;width:100%;max-width:720px;margin:0 auto;max-height:90vh;overflow:auto;border-radius:24px 24px 0 0;padding:20px}
.opts{display:grid;grid-template-columns:1fr 1fr;gap:10px}
.opt{background:#1a0a0e;border:2px solid #c8a45d22;border-radius:16px;padding:14px;text-align:center;cursor:pointer}
.opt b{display:block;margin:4px 0}.opt small{color:#b8a98e}
.opt.on{border-color:#c8a45d;background:#2a0a12}
.sws{display:flex;gap:10px}
.sw{flex:1;border:3px solid transparent;border-radius:12px;padding:10px 4px;text-align:center;font-size:13px;font-weight:700;cursor:pointer;color:#fff}
.sw.on{border-color:#c8a45d}
.soon{min-height:calc(100vh - 150px);display:flex;flex-direction:column;align-items:center;justify-content:center;text-align:center;gap:6px}
.soon h2{font-size:64px;margin:0;letter-spacing:6px;color:#c8a45d;text-shadow:0 0 30px #c8a45d55}
.acc{min-height:calc(100vh - 100px);display:flex;flex-direction:column;justify-content:center;gap:22px}
.idc{position:relative;overflow:hidden;border-radius:28px;background:linear-gradient(145deg,#7c0b20,#3b0711 55%,#120407);border:1px solid #c8a45d77;box-shadow:0 30px 70px #000a,inset 0 1px 0 #ffffff20;padding:0 20px 24px;text-align:center}
.idc .bn{height:120px;margin:0 -20px;background:linear-gradient(120deg,var(--a,#a30d26),#210409)}
.idc .bn:after{content:"";display:block;height:100%;background:radial-gradient(circle at 20% 0,rgba(255,255,255,.3),transparent 55%)}
.idc .av{width:132px;height:132px;border-radius:50%;margin:-66px auto 0;padding:5px;background:conic-gradient(#c8a45d,#7c0b20,#c8a45d,#7c0b20,#c8a45d);box-shadow:0 0 40px #c8a45d44}
.idc .av img{width:100%;height:100%;border-radius:50%;object-fit:cover;border:4px solid #080808;background:#080808}
.idc h2{margin:14px 0 2px;font-size:26px;color:#fff2cf}
.idc .un{color:#d9c28f;direction:ltr}
.stats{display:grid;grid-template-columns:repeat(3,1fr);gap:10px;margin-top:20px}
.stats div{background:#0006;border:1px solid #c8a45d33;border-radius:16px;padding:12px 4px}
.stats b{display:block;font-size:15px}.stats span{font-size:11px;color:#b8a98e}
.hint{text-align:center;color:#c8a45d;animation:bob 1.6s infinite}
@keyframes bob{50%{transform:translateY(8px)}}
.stars{display:flex;justify-content:center;gap:6px;direction:ltr;margin:14px 0}
.star{border:0;background:none;font-size:40px;color:#3a1a1f;cursor:pointer;padding:0}
.star.on{color:#c8a45d;text-shadow:0 0 14px #c8a45d88}
.avg{text-align:center;color:#b8a98e}
"""

MENU_JS = ("<script>(function(){var b=document.getElementById('hb'),m=document.getElementById('menu');"
           "b.onclick=function(v){v.stopPropagation();m.classList.toggle('open')};"
           "document.addEventListener('click',function(v){if(!m.contains(v.target))m.classList.remove('open')})})();</script>")


def fill(tpl: str, **kw) -> str:
    return re.sub(r"__([A-Z]+)__", lambda m: kw.get(m.group(1), m.group(0)), tpl)


def page(title: str, body: str, status: int = 200) -> HTMLResponse:
    doc = (
        '<!doctype html><html lang="ar" dir="rtl"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        '<meta name="theme-color" content="#080808">'
        f'<title>{e(title)}</title><style>{CSS}</style></head>'
        f'<body>{body}</body></html>'
    )
    return HTMLResponse(doc, status_code=status, headers={"Cache-Control": "no-store"})


def app_page(sess: dict, title: str, body: str, status: int = 200) -> HTMLResponse:
    top = f"""
    <header class="top">
      <button class="hb" id="hb" aria-label="القائمة"><i></i><i></i><i></i></button>
      <a class="chip" href="/account"><img src="{e(sess['avatar'])}" alt=""><span>{e(sess['user'])}</span></a>
    </header>
    <nav class="menu" id="menu">
      <h3>الأقسام</h3>
      <a href="/tickets"><span>🎫 التكت</span></a>
      <a href="/soon/commands"><span>⌨️ الأوامر</span><span class="tag">SOON</span></a>
      <a href="/soon/protection"><span>🛡️ حماية السيرفر</span><span class="tag">SOON</span></a>
      <a href="/account"><span>👤 حسابي</span></a>
    </nav>"""
    return page(title, f'{top}<main class="wrap">{body}</main>{MENU_JS}', status)


def get_session(request: Request) -> dict | None:
    return SESSIONS.get(request.session.get("sid", ""))


def csrf_ok(sess: dict, token: str) -> bool:
    return secrets.compare_digest(token.encode(), sess["csrf"].encode())


def flash_html(sess: dict) -> str:
    f = sess.pop("flash", None)
    if not f:
        return ""
    return f'<div class="card {"ok" if f[0] == "ok" else "err"}">{e(f[1])}</div>'


def avatar_url(u: dict) -> str:
    if u.get("avatar"):
        ext = "gif" if u["avatar"].startswith("a_") else "png"
        return f"https://cdn.discordapp.com/avatars/{u['id']}/{u['avatar']}.{ext}?size=256"
    return f"https://cdn.discordapp.com/embed/avatars/{(int(u['id']) >> 22) % 6}.png"


# ====================== تنظيف المدخلات ======================
def clean_emoji(s: str) -> str:
    s = (s or "").strip()
    return s if (EMOJI_RE.fullmatch(s) or CUSTOM_EMOJI_RE.fullmatch(s)) else ""


def clean_style(s: str) -> str:
    return s if s in STYLES else "primary"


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
        elif old.startswith("/uploads/"):
            new = old
        else:
            new = ""
    if old.startswith("/uploads/") and new != old:
        (UPLOAD_DIR / old.rsplit("/", 1)[-1]).unlink(missing_ok=True)
    return new


# ====================== قالب صفحة التكت ======================
EDITOR = """
<div class="row"><h1>🎫 __GNAME__</h1><a class="btn alt sm" href="/tickets">رجوع</a></div>
__FLASH__
<div class="card">
  <div class="lbl">👁️ معاينة مباشرة</div>
  <div class="dc">
    <div class="dcbar" id="pe"><div class="dct" id="pt"></div><div class="dcd" id="pd"></div><img id="pi" alt=""></div>
    <div class="pbrow" id="pbx"></div>
  </div>
  <div class="lbl s">داخل التذكرة</div>
  <div class="dc"><div class="pbrow" id="pbi" style="margin:0"></div><div class="muted" id="psv"></div></div>
</div>

<form id="f" method="post" enctype="multipart/form-data" class="card">
  <input type="hidden" name="csrf" value="__CSRF__">
  <div id="hid"></div>

  <h3>✍️ المحتوى</h3>
  <label>العنوان</label>
  <input name="title" maxlength="80" value="__TITLE__" required>
  <label>الوصف</label>
  <textarea name="description" rows="3" maxlength="1500">__DESC__</textarea>
  <label>اللون</label>
  <input type="color" name="color" value="__COLOR__">
  <label>الصورة (اختياري)</label>
  <div class="imgrow">
    <label class="btn alt sm" for="file" style="margin:0">📷 اختر من المعرض</label>
    <input type="file" id="file" name="image_file" accept="image/*" hidden>
    <label class="chk"><input type="checkbox" name="remove_image" value="1" id="rm"> بدون صورة</label>
  </div>
  <input name="image_url" id="iu" placeholder="أو الصق رابط صورة https://..." value="__IMGURL__">

  <div class="sep"></div>
  <h3>🔘 الأزرار</h3>
  <div class="lbl s">أزرار اللوحة (خارج التذكرة)</div>
  <div id="lp"></div>
  <div class="lbl s">أزرار داخل التذكرة</div>
  <div id="li"></div>
  <br>
  <button type="button" class="btn alt wide" id="addb">➕ إضافة زر</button>

  <div class="sep"></div>
  <h3>📝 الاستبيان</h3>
  <p class="muted">أسئلة تطلع للعضو قبل ما تنفتح التذكرة (حد أقصى 5).</p>
  <div id="ls"></div>
  <br>
  <button type="button" class="btn alt wide" id="adds">➕ إضافة استبيان</button>

  <div class="sep"></div>
  <h3>⚙️ الإعدادات</h3>
  <label>الكاتيقوري (وين تنفتح التذاكر)</label>
  <select name="category_id">__CATOPTS__</select>
  <label>روم السجل (فتح وإغلاق التذاكر)</label>
  <select name="log_channel_id">__LOGOPTS__</select>
  <label>رتب فريق الدعم</label>
  <div class="chips">__ROLES__</div>
  <label>أقصى عدد تذاكر مفتوحة للعضو الواحد</label>
  <input type="number" name="max_open" min="1" max="5" value="__MAXOPEN__">
  <label>رسالة الترحيب داخل التذكرة (استخدم {user} لمنشن العضو)</label>
  <textarea name="welcome" rows="3" maxlength="1000">__WELCOME__</textarea>

  <br><button type="submit" class="btn wide">💾 حفظ</button>
</form>

__SENDBOX__

<div class="ov" id="ov"><div class="sheet">
  <h3>➕ إضافة زر</h3>
  <label>وين يظهر الزر؟</label>
  <div class="opts">
    <div class="opt on" data-act="place" data-v="out"><div>🎫</div><b>خارج التذكرة</b><small>في لوحة التكت</small></div>
    <div class="opt" data-act="place" data-v="in"><div>💬</div><b>داخل التذكرة</b><small>داخل روم التذكرة</small></div>
  </div>
  <div id="typebox" style="display:none">
    <label>وظيفة الزر</label>
    <div class="opts">
      <div class="opt on" data-act="type" data-v="close"><div>🔒</div><b>إغلاق</b></div>
      <div class="opt" data-act="type" data-v="claim"><div>✋</div><b>استلام</b></div>
    </div>
  </div>
  <label>اسم الزر</label><input id="bl" maxlength="80" placeholder="مثال: فتح تذكرة">
  <label>إيموجي (اختياري)</label><input id="be" maxlength="40" placeholder="🎫">
  <label>لون الزر</label>
  <div class="sws">
    <div class="sw on" data-act="style" data-v="primary" style="background:#5865f2">أزرق</div>
    <div class="sw" data-act="style" data-v="secondary" style="background:#4e5058">رمادي</div>
    <div class="sw" data-act="style" data-v="success" style="background:#248046">أخضر</div>
    <div class="sw" data-act="style" data-v="danger" style="background:#da373c">أحمر</div>
  </div>
  <p class="muted" id="bmsg" style="color:#ff9393;min-height:18px"></p>
  <div class="row" style="margin:0"><button type="button" class="btn" id="ok" style="flex:1">إضافة</button>
  <button type="button" class="btn alt" id="cl">إلغاء</button></div>
</div></div>

<script>
(function(){
var S=__INIT__;
var F=document.getElementById('f').elements;
function $(i){return document.getElementById(i)}
function el(t,c,x){var n=document.createElement(t);if(c)n.className=c;if(x!==undefined)n.textContent=x;return n}
function hid(n,v){var i=document.createElement('input');i.type='hidden';i.name=n;i.value=v;return i}
var COL={primary:'#5865f2',secondary:'#4e5058',success:'#248046',danger:'#da373c'};
var TN={close:'إغلاق',claim:'استلام'};
var pb=S.panel_buttons,ib=S.inside_buttons,img=S.image||'';
var place='out',typ='close',sty='primary';

function txt(b){return (b.emoji?b.emoji+' ':'')+b.label}
function pbtn(b){var s=el('span','pbn',txt(b));s.style.background=COL[b.style]||COL.primary;return s}
function item(b,sub,del){
  var r=el('div','it'),d=el('i','dot');d.style.background=COL[b.style]||COL.primary;
  r.appendChild(d);r.appendChild(el('span','',txt(b)));
  if(sub)r.appendChild(el('small','',sub));
  var x=el('button','x','✕');x.type='button';x.onclick=del;r.appendChild(x);return r}
function render(){
  var h=$('hid');h.textContent='';$('lp').textContent='';$('li').textContent='';
  pb.forEach(function(b,i){
    h.appendChild(hid('pb_label',b.label));h.appendChild(hid('pb_emoji',b.emoji||''));h.appendChild(hid('pb_style',b.style));
    $('lp').appendChild(item(b,'',function(){pb.splice(i,1);render()}));
  });
  ib.forEach(function(b,i){
    h.appendChild(hid('ib_type',b.type));h.appendChild(hid('ib_label',b.label));h.appendChild(hid('ib_emoji',b.emoji||''));h.appendChild(hid('ib_style',b.style));
    $('li').appendChild(item(b,TN[b.type]||'',function(){ib.splice(i,1);render()}));
  });
  prev();
}
function prev(){
  $('pt').textContent=F['title'].value;
  $('pd').textContent=F['description'].value;
  $('pe').style.setProperty('--c',F['color'].value);
  var im=$('pi');
  if(img){im.src=img;im.style.display='block'}else{im.removeAttribute('src');im.style.display='none'}
  var x=$('pbx');x.textContent='';pb.forEach(function(b){x.appendChild(pbtn(b))});
  var y=$('pbi');y.textContent='';ib.forEach(function(b){y.appendChild(pbtn(b))});
  var n=document.querySelectorAll('#ls input').length;
  $('psv').textContent=n?('📝 استبيان: '+n+' أسئلة قبل فتح التذكرة'):'';
}
['title','description','color'].forEach(function(n){F[n].addEventListener('input',prev)});

function addQ(v){
  if(typeof v!=='string')v='';
  if(document.querySelectorAll('#ls input').length>=5)return;
  var r=el('div','it'),i=document.createElement('input');
  i.name='sv_q';i.maxLength=45;i.placeholder='اكتب السؤال (حد أقصى 45 حرف)';i.value=v;i.oninput=prev;
  r.appendChild(i);
  var x=el('button','x','✕');x.type='button';x.onclick=function(){r.remove();prev()};
  r.appendChild(x);$('ls').appendChild(r);prev();
}
S.survey.forEach(function(q){addQ(q)});
$('adds').onclick=function(){addQ('')};

$('file').onchange=function(){
  var f=this.files[0];if(!f)return;var r=new FileReader();
  r.onload=function(){img=r.result;$('rm').checked=false;$('iu').value='';prev()};r.readAsDataURL(f)};
$('iu').oninput=function(){var v=this.value.trim();img=v.indexOf('https://')===0?v:'';$('rm').checked=false;prev()};
$('rm').onchange=function(){
  if(this.checked){img='';$('file').value='';$('iu').value=''}else{img=S.image||''}prev()};

function mark(a,v){document.querySelectorAll('[data-act="'+a+'"]').forEach(function(n){n.classList.toggle('on',n.getAttribute('data-v')===v)})}
document.addEventListener('click',function(ev){
  var t=ev.target.closest('[data-act]');if(!t)return;
  var a=t.getAttribute('data-act'),v=t.getAttribute('data-v');
  if(a==='place'){place=v;mark('place',v);$('typebox').style.display=v==='in'?'block':'none'}
  else if(a==='type'){typ=v;mark('type',v)}
  else if(a==='style'){sty=v;mark('style',v)}
});
$('addb').onclick=function(){$('bmsg').textContent='';$('ov').classList.add('open')};
$('cl').onclick=function(){$('ov').classList.remove('open')};
$('ok').onclick=function(){
  var l=$('bl').value.trim(),em=$('be').value.trim();
  if(!l){$('bmsg').textContent='اكتب اسم الزر';return}
  if(place==='out'){
    if(pb.length>=5){$('bmsg').textContent='الحد الأقصى 5 أزرار في اللوحة';return}
    pb.push({label:l,emoji:em,style:sty});
  }else{
    if(ib.length>=4){$('bmsg').textContent='الحد الأقصى 4 أزرار داخل التذكرة';return}
    ib.push({type:typ,label:l,emoji:em,style:sty});
  }
  $('bl').value='';$('be').value='';$('ov').classList.remove('open');render();
};
var sb=$('sendbtn');
if(sb)sb.onclick=function(){var f=$('sendf');f.style.display=f.style.display==='none'?'block':'none'};
render();
})();
</script>
"""

SENDBOX = """
<div class="card">
  <button type="button" class="btn wide" id="sendbtn">📤 إرسال التكت</button>
  <form id="sendf" method="post" action="/tickets/__GID__/send" style="display:none">
    <input type="hidden" name="csrf" value="__CSRF__">
    <label>اختر الروم اللي ينرسل فيه</label>
    <select name="channel_id" required>__CHOPTS__</select>
    <br><br><button class="btn wide" type="submit">إرسال الآن 🚀</button>
  </form>
</div>"""

NOT_SAVED = '<div class="card muted">💡 احفظ أول، وبعدها يظهر لك زر إرسال التكت.</div>'


def opts(items, selected, empty: str | None) -> str:
    out = f'<option value="0">{empty}</option>' if empty else ""
    for i, n in items:
        sel = " selected" if str(i) == str(selected) else ""
        out += f'<option value="{i}"{sel}>{e(n)}</option>'
    return out


def json_for_script(obj) -> str:
    return (json.dumps(obj, ensure_ascii=False)
            .replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026"))


# ====================== التطبيق ======================
def create_app(bot) -> FastAPI:
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    app.state.bot = bot
    app.add_middleware(
        SessionMiddleware, secret_key=SESSION_SECRET,
        same_site="lax", https_only=True, max_age=86400,
    )

    # ---------- الصفحة الأولى ----------
    @app.get("/")
    async def home(request: Request):
        if get_session(request):
            return RedirectResponse("/dashboard")
        return HTMLResponse(LANDING, headers={"Cache-Control": "no-store"})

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
        if not code or not expected or not secrets.compare_digest(state.encode(), expected.encode()):
            return RedirectResponse("/")
        async with httpx.AsyncClient(timeout=10) as http:
            r = await http.post(f"{API}/oauth2/token", data={
                "client_id": CLIENT_ID, "client_secret": CLIENT_SECRET,
                "grant_type": "authorization_code", "code": code,
                "redirect_uri": REDIRECT_URI,
            })
            if r.status_code != 200:
                return page("خطأ", '<div class="wrap"><div class="card err">فشل تسجيل الدخول، جرب مرة ثانية.</div>'
                                   '<a class="btn" href="/">رجوع</a></div>', 400)
            h = {"Authorization": f"Bearer {r.json()['access_token']}"}
            ur = await http.get(f"{API}/users/@me", headers=h)
            gr = await http.get(f"{API}/users/@me/guilds", headers=h)
        if ur.status_code != 200 or gr.status_code != 200:
            return RedirectResponse("/")

        u = ur.json()
        guilds = {
            g["id"]: {"name": g["name"], "icon": g.get("icon")}
            for g in gr.json()
            if g.get("owner") or int(g.get("permissions", 0)) & 0x28
        }
        sid = secrets.token_urlsafe(32)
        SESSIONS[sid] = {
            "uid": int(u["id"]),
            "user": u.get("global_name") or u["username"],
            "username": u["username"],
            "avatar": avatar_url(u),
            "accent": u.get("accent_color"),
            "guilds": guilds,
            "csrf": secrets.token_urlsafe(24),
        }
        request.session["sid"] = sid
        return RedirectResponse("/dashboard")

    @app.post("/logout")
    async def logout(request: Request, csrf: str = Form("")):
        sess = get_session(request)
        if sess and csrf_ok(sess, csrf):
            SESSIONS.pop(request.session.pop("sid", ""), None)
        return RedirectResponse("/", status_code=303)

    # ---------- بعد الدخول: صفحة فاضية ----------
    @app.get("/dashboard")
    async def dashboard(request: Request):
        sess = get_session(request)
        if not sess:
            return RedirectResponse("/")
        return app_page(sess, "لوحة التحكم", "")

    # ---------- قريباً ----------
    @app.get("/soon/{name}")
    async def soon(request: Request, name: str):
        sess = get_session(request)
        if not sess:
            return RedirectResponse("/")
        title = {"commands": "الأوامر", "protection": "حماية السيرفر"}.get(name)
        if not title:
            return RedirectResponse("/dashboard")
        return app_page(sess, title, f'<div class="soon"><h2>SOON</h2><b>قسم {e(title)}</b>'
                                     '<span class="muted">قريباً إن شاء الله 🔥</span></div>')

    # ---------- حسابي ----------
    @app.get("/account")
    async def account(request: Request):
        sess = get_session(request)
        if not sess:
            return RedirectResponse("/")
        db = request.app.state.bot.db
        mine = await db.get_rating(sess["uid"])
        avg, cnt = await db.rating_stats()
        created = datetime.fromtimestamp(
            ((sess["uid"] >> 22) + 1420070400000) / 1000, tz=timezone.utc).strftime("%Y-%m-%d")
        accent = f"#{sess['accent']:06x}" if sess.get("accent") else "#a30d26"
        stars = "".join(
            f'<button type="button" class="star{" on" if mine >= n else ""}" data-v="{n}">★</button>'
            for n in range(1, 7))
        avg_txt = (f"⭐ {avg:.1f} من 6 • {cnt} تقييم" if cnt else "كن أول من يقيّم البوت ✨")
        notice = flash_html(sess)
        body = f"""
        <section class="acc">
          <div class="idc" style="--a:{accent}">
            <div class="bn"></div>
            <div class="av"><img src="{e(sess['avatar'])}" alt=""></div>
            <h2>{e(sess['user'])}</h2>
            <div class="un">@{e(sess['username'])}</div>
            <div class="stats">
              <div><b>{len(sess['guilds'])}</b><span>سيرفر تديره</span></div>
              <div><b>{created}</b><span>إنشاء الحساب</span></div>
              <div><b>{str(sess['uid'])[-6:]}</b><span>آخر أرقام ID</span></div>
            </div>
          </div>
          <div class="hint">اسحب للأسفل ⌄</div>
        </section>
        <section id="rate">
          {notice}
          <div class="card">
            <h3 style="text-align:center">⭐ قيّم البوت</h3>
            <div class="avg">{avg_txt}</div>
            <form method="post" action="/rate">
              <input type="hidden" name="csrf" value="{e(sess['csrf'])}">
              <input type="hidden" name="stars" id="sv" value="{mine}">
              <div class="stars">{stars}</div>
              <button class="btn wide" type="submit">إرسال التقييم</button>
            </form>
          </div>
          <form method="post" action="/logout">
            <input type="hidden" name="csrf" value="{e(sess['csrf'])}">
            <button class="btn out" type="submit">🚪 تسجيل الخروج</button>
          </form>
        </section>
        <script>(function(){{var s=document.querySelectorAll('.star'),i=document.getElementById('sv');
        s.forEach(function(b){{b.onclick=function(){{var v=+b.getAttribute('data-v');i.value=v;
        s.forEach(function(x){{x.classList.toggle('on',+x.getAttribute('data-v')<=v)}})}}}})}})();</script>"""
        return app_page(sess, "حسابي", body)

    @app.post("/rate")
    async def rate(request: Request, csrf: str = Form(""), stars: str = Form("0")):
        sess = get_session(request)
        if not sess:
            return RedirectResponse("/", status_code=303)
        if csrf_ok(sess, csrf) and stars.isdigit() and 1 <= int(stars) <= 6:
            await request.app.state.bot.db.set_rating(sess["uid"], int(stars))
            sess["flash"] = ("ok", "شكراً على تقييمك 💛")
        else:
            sess["flash"] = ("err", "اختر عدد النجوم أول.")
        return RedirectResponse("/account#rate", status_code=303)

    # ---------- التكت: اختيار السيرفر ----------
    def guard(request: Request, gid: int):
        sess = get_session(request)
        if not sess:
            return None, None, RedirectResponse("/")
        guild = request.app.state.bot.get_guild(gid)
        if str(gid) not in sess["guilds"] or guild is None:
            return None, None, app_page(
                sess, "ممنوع", '<div class="card err">ما عندك صلاحية على هذا السيرفر.</div>'
                               '<a class="btn" href="/tickets">رجوع</a>', 403)
        return sess, guild, None

    @app.get("/tickets")
    async def tickets_list(request: Request):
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
                act = f'<a class="btn sm" href="/tickets/{gid}">تعديل</a>'
            else:
                q = urlencode({"client_id": CLIENT_ID, "scope": "bot applications.commands",
                               "permissions": BOT_PERMS, "guild_id": gid,
                               "disable_guild_select": "true"})
                act = f'<a class="btn sm alt" href="https://discord.com/oauth2/authorize?{q}">إضافة البوت</a>'
            rows += f'<div class="card row g">{img}<b class="gn">{e(g["name"])}</b>{act}</div>'
        if not rows:
            rows = '<div class="card muted">ما لقيت سيرفرات تملك فيها صلاحية Manage Server.</div>'
        return app_page(sess, "التكت", f'<div class="row"><h1>🎫 التكت</h1></div>'
                                       f'<p class="muted">اختر السيرفر اللي تبي تعدّل تكته</p>{rows}')

    # ---------- التكت: صفحة التعديل ----------
    @app.get("/tickets/{gid}")
    async def tickets_edit(request: Request, gid: int):
        sess, guild, deny = guard(request, gid)
        if deny:
            return deny
        s = await request.app.state.bot.db.get_ticket_settings(gid)

        cats = [(c.id, c.name) for c in guild.categories][:100]
        chans = [(c.id, f"# {c.name}") for c in guild.text_channels][:100]
        roles = [r for r in reversed(guild.roles) if not r.is_default() and not r.managed][:60]
        sel = set(s["support_roles"])
        chips = "".join(
            f'<label class="chipc"><input type="checkbox" name="support_roles" value="{r.id}"'
            f'{" checked" if r.id in sel else ""}><span>{e(r.name)}</span></label>'
            for r in roles) or '<span class="muted">ما فيه رتب</span>'

        img = s["image"]
        init = {"panel_buttons": s["panel_buttons"], "inside_buttons": s["inside_buttons"],
                "survey": s["survey"], "image": img}
        sendbox = fill(SENDBOX, GID=str(gid), CSRF=e(sess["csrf"]),
                       CHOPTS=opts(chans, 0, None)) if s["saved"] else NOT_SAVED
        body = fill(
            EDITOR,
            GNAME=e(sess["guilds"][str(gid)]["name"]), FLASH=flash_html(sess),
            CSRF=e(sess["csrf"]), TITLE=e(s["title"]), DESC=e(s["description"]),
            COLOR=e(s["color"] if HEX_RE.fullmatch(s["color"]) else "#B3121B"),
            IMGURL=e(img if img.startswith("https://") else ""),
            CATOPTS=opts(cats, s["category_id"], "بدون كاتيقوري"),
            LOGOPTS=opts(chans, s["log_channel_id"], "بدون سجل"),
            ROLES=chips, MAXOPEN=str(s["max_open"]), WELCOME=e(s["welcome"]),
            SENDBOX=sendbox, INIT=json_for_script(init),
        )
        return app_page(sess, "تعديل التكت", body)

    @app.post("/tickets/{gid}")
    async def tickets_save(
        request: Request, gid: int,
        csrf: str = Form(""), title: str = Form(""), description: str = Form(""),
        color: str = Form("#B3121B"), image_url: str = Form(""),
        remove_image: str = Form(""), category_id: str = Form("0"),
        log_channel_id: str = Form("0"), max_open: str = Form("1"),
        welcome: str = Form(""), support_roles: list[str] = Form([]),
        pb_label: list[str] = Form([]), pb_emoji: list[str] = Form([]), pb_style: list[str] = Form([]),
        ib_type: list[str] = Form([]), ib_label: list[str] = Form([]),
        ib_emoji: list[str] = Form([]), ib_style: list[str] = Form([]),
        sv_q: list[str] = Form([]),
        image_file: UploadFile | None = File(None),
    ):
        sess, guild, deny = guard(request, gid)
        if deny:
            return deny
        back = RedirectResponse(f"/tickets/{gid}", status_code=303)
        if not csrf_ok(sess, csrf):
            sess["flash"] = ("err", "انتهت الجلسة، حدّث الصفحة وجرب مرة ثانية.")
            return back

        db = request.app.state.bot.db
        old = await db.get_ticket_settings(gid)

        title = title.strip()[:80]
        if not title:
            sess["flash"] = ("err", "العنوان مطلوب.")
            return back

        try:
            image = await handle_image(old["image"], image_url, bool(remove_image), image_file)
        except ValueError as ex:
            sess["flash"] = ("err", str(ex))
            return back

        def at(lst, i):
            return lst[i] if i < len(lst) else ""

        pbs = []
        for i, lab in enumerate(pb_label[:5]):
            lab = lab.strip()[:80]
            if lab:
                pbs.append({"label": lab, "emoji": clean_emoji(at(pb_emoji, i)),
                            "style": clean_style(at(pb_style, i))})
        if not pbs:
            pbs = [{"label": "فتح تذكرة", "emoji": "🎫", "style": "primary"}]

        ibs = []
        for i, lab in enumerate(ib_label[:4]):
            lab = lab.strip()[:80]
            typ = at(ib_type, i)
            if lab and typ in ("close", "claim"):
                ibs.append({"type": typ, "label": lab, "emoji": clean_emoji(at(ib_emoji, i)),
                            "style": clean_style(at(ib_style, i))})
        if not any(b["type"] == "close" for b in ibs):
            ibs.append({"type": "close", "label": "إغلاق", "emoji": "🔒", "style": "danger"})

        survey = [q.strip()[:45] for q in sv_q if q.strip()][:5]

        cat_ids = {c.id for c in guild.categories}
        chan_ids = {c.id for c in guild.text_channels}
        role_ids = {r.id for r in guild.roles if not r.is_default()}

        def to_int(v):
            return int(v) if v.isdigit() else 0

        cat = to_int(category_id)
        log_ch = to_int(log_channel_id)
        new = dict(old)
        new.update({
            "saved": True,
            "title": title,
            "description": description.strip()[:1500],
            "color": color if HEX_RE.fullmatch(color) else "#B3121B",
            "image": image,
            "category_id": cat if cat in cat_ids else 0,
            "log_channel_id": log_ch if log_ch in chan_ids else 0,
            "support_roles": [int(r) for r in support_roles if r.isdigit() and int(r) in role_ids][:10],
            "max_open": max(1, min(5, to_int(max_open) or 1)),
            "welcome": welcome.strip()[:1000] or old["welcome"],
            "panel_buttons": pbs,
            "inside_buttons": ibs,
            "survey": survey,
        })
        await db.set_ticket_settings(gid, new)
        sess["flash"] = ("ok", "✅ تم الحفظ. تقدر الحين ترسل التكت للروم اللي تبيه.")
        return back

    @app.post("/tickets/{gid}/send")
    async def tickets_send(request: Request, gid: int,
                           csrf: str = Form(""), channel_id: str = Form("")):
        sess, guild, deny = guard(request, gid)
        if deny:
            return deny
        back = RedirectResponse(f"/tickets/{gid}", status_code=303)
        if not csrf_ok(sess, csrf):
            sess["flash"] = ("err", "انتهت الجلسة، حدّث الصفحة.")
            return back
        channel = guild.get_channel(int(channel_id)) if channel_id.isdigit() else None
        if not isinstance(channel, discord.TextChannel):
            sess["flash"] = ("err", "اختر روم نصي صحيح.")
            return back
        cog = request.app.state.bot.get_cog("Tickets")
        if cog is None:
            sess["flash"] = ("err", "ملف cogs/tickets.py غير مرفوع أو ما اشتغل.")
            return back
        s = await request.app.state.bot.db.get_ticket_settings(gid)
        err = await cog.send_panel(channel, s)
        sess["flash"] = ("err", err) if err else ("ok", f"✅ تم إرسال التكت في #{channel.name}")
        return back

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
