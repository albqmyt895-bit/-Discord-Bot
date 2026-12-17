import importlib
import logging
import time

import discord
from discord.ext import commands

log = logging.getLogger("bot")

SQL = """
CREATE TABLE IF NOT EXISTS panels (
    id INTEGER PRIMARY KEY AUTOINCREMENT, guild_id INTEGER NOT NULL, kind TEXT NOT NULL,
    name TEXT NOT NULL, channel_id INTEGER DEFAULT 0, message_id INTEGER DEFAULT 0,
    sent_ts REAL DEFAULT 0, created_ts REAL NOT NULL, data TEXT NOT NULL DEFAULT '{}',
    UNIQUE (guild_id, kind));
"""

KINDS = {
    "ticket": ("🎫", "لوحة التكت"),
    "rules": ("📜", "لوحة القوانين"),
    "suggest": ("💡", "لوحة الاقتراحات"),
    "rating": ("⭐", "لوحة التقييم"),
    "announce": ("📢", "لوحة الإعلانات"),
    "info": ("ℹ️", "لوحة معلومات السيرفر"),
}
DESC = {
    "ticket": "الأعضاء يفتحون تذاكر من أزرار اللوحة",
    "rules": "عرض قوانين السيرفر وزر الموافقة",
    "suggest": "استقبال الاقتراحات والتصويت عليها",
    "rating": "تقييم خدمات السيرفر بالنجوم",
    "announce": "نشر الإعلانات والتنبيهات المهمة",
    "info": "معلومات السيرفر في لوحة واحدة",
}
READY = {"ticket"}

PCSS = """
.pgrid{display:grid;grid-template-columns:1fr 1fr;gap:12px}
.pc{display:flex;flex-direction:column;align-items:center;text-align:center;gap:8px;margin:0}
.pc .ic{font-size:40px}.pc h3{margin:0;font-size:16px}
.pc p{margin:0;font-size:12px;color:#b8a98e;min-height:34px}
.pill{font-size:12px;padding:3px 10px;border-radius:20px;border:1px solid #c8a45d55;color:#b8a98e;display:inline-block}
.pill.on{background:#12351f;border-color:#2c6b45;color:#9be8b3}
.pill.soon{background:#140a0d;color:#c8a45d}
.acts{display:flex;gap:8px;flex-wrap:wrap;margin-top:10px;align-items:center}
.acts select{flex:1;min-width:150px}
"""


def _i(v, d=0) -> int:
    try:
        return int(v)
    except (TypeError, ValueError):
        return d


class Panels(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    async def cog_load(self):
        db = self.bot.db.conn
        await db.executescript(SQL)
        await db.commit()
        # بطاقة «اللوحات» تحل محل بطاقة «التكتات» في صفحة الأقسام
        D = importlib.import_module("dashboard")
        D.SECTIONS[:] = [s for s in D.SECTIONS if s["key"] != "tickets"]
        D.register_section("panels", 1, "🧩", "اللوحات",
                           "التكت والقوانين والاقتراحات والتقييم والإعلانات", "/g/{gid}/panels", cat="main")
        web = getattr(self.bot, "web", None)
        if web is not None:
            register_web(web, self)

    # ---------- قاعدة البيانات ----------
    async def get(self, gid: int, kind: str):
        cur = await self.bot.db.conn.execute(
            "SELECT * FROM panels WHERE guild_id = ? AND kind = ?", (gid, kind))
        row = await cur.fetchone()
        return dict(row) if row else None

    async def ensure(self, gid: int, kind: str) -> dict:
        p = await self.get(gid, kind)
        if p is None:
            await self.bot.db.conn.execute(
                "INSERT OR IGNORE INTO panels (guild_id, kind, name, created_ts) VALUES (?, ?, ?, ?)",
                (gid, kind, KINDS[kind][1], time.time()))
            await self.bot.db.conn.commit()
            p = await self.get(gid, kind)
        return p

    # ---------- النشر ----------
    async def remove_message(self, guild: discord.Guild, p: dict):
        if not p or not p["message_id"] or not p["channel_id"]:
            return
        ch = guild.get_channel(p["channel_id"])
        if ch is None:
            return
        try:
            await ch.get_partial_message(p["message_id"]).delete()
        except discord.HTTPException:
            pass

    async def publish(self, guild: discord.Guild, kind: str, channel_id: int) -> str | None:
        if kind not in READY:
            return "هذا النوع ما انفتح بعد."
        channel = guild.get_channel(channel_id)
        if not isinstance(channel, discord.TextChannel):
            return "اختر روم نصي صحيح."
        perms = channel.permissions_for(guild.me)
        if not (perms.view_channel and perms.send_messages and perms.embed_links):
            return "البوت ما عنده صلاحية الإرسال أو الـ Embed في هذا الروم."

        TK = importlib.import_module("cogs.tickets")
        s = await self.bot.db.get_ticket_settings(guild.id)
        if not s["support_roles"]:
            return "حدد رتب الإدارة أول من قسم التكتات (القسم 6)."
        embed = discord.Embed(title=s["title"], description=s["description"] or None,
                              color=TK.hex_color(s["color"]))
        if s["image"]:
            embed.set_image(url=TK.abs_url(s["image"]))
        view = discord.ui.View(timeout=None)
        for i, b in enumerate(s["panel_buttons"][:6]):
            it = TK.TicketButton("open", b["id"], b["label"], b["emoji"],
                                 TK.STYLES.get(b["style"], discord.ButtonStyle.primary))
            it.row = i // 3
            view.add_item(it)

        p = await self.ensure(guild.id, kind)
        await self.remove_message(guild, p)
        try:
            msg = await channel.send(embed=embed, view=view)
        except discord.HTTPException:
            return "فشل النشر، تأكد من الإيموجي والصورة وصلاحيات البوت."
        await self.bot.db.conn.execute(
            "UPDATE panels SET channel_id = ?, message_id = ?, sent_ts = ? WHERE id = ?",
            (channel.id, msg.id, time.time(), p["id"]))
        await self.bot.db.conn.commit()
        return None

    async def delete(self, guild: discord.Guild, kind: str):
        p = await self.get(guild.id, kind)
        if p:
            await self.remove_message(guild, p)
            await self.bot.db.conn.execute("DELETE FROM panels WHERE id = ?", (p["id"],))
            await self.bot.db.conn.commit()

    # ---------- الصلاحيات ----------
    async def is_admin(self, guild: discord.Guild, uid: int) -> bool:
        if uid == guild.owner_id:
            return True
        m = guild.get_member(uid)
        if m is None:
            try:
                m = await guild.fetch_member(uid)
            except discord.HTTPException:
                return False
        return bool(m.guild_permissions.administrator)


def register_web(app, cog: Panels):
    import dashboard as D
    from fastapi import Request
    from fastapi.responses import JSONResponse, RedirectResponse

    bot, e, jerr = cog.bot, D.e, D.jerr

    async def pguard(request: Request, gid: int):
        sess = D.get_session(request)
        if not sess:
            return None, None, RedirectResponse("/")
        guild = bot.get_guild(gid)
        if guild is None or str(gid) not in sess["guilds"] or not await cog.is_admin(guild, sess["uid"]):
            return sess, None, D.app_page(sess, "ممنوع",
                '<div class="card err">قسم اللوحات لأصحاب صلاحية Administrator فقط.</div>'
                f'<a class="btn" href="/g/{gid}">رجوع</a>', 403)
        if sess.get("gid") != gid:
            sess["gid"] = gid
            D.remember(request, sess)
        return sess, guild, None

    async def jguard(request: Request, gid: int):
        sess = D.get_session(request)
        if not sess:
            return None, None, jerr("انتهت الجلسة، سجّل دخول من جديد.", 401)
        guild = bot.get_guild(gid)
        if guild is None or str(gid) not in sess["guilds"] or not await cog.is_admin(guild, sess["uid"]):
            return None, None, jerr("قسم اللوحات لأصحاب Administrator فقط.", 403)
        if not D.csrf_ok(sess, request.headers.get("x-csrf", "")):
            return None, None, jerr("انتهت الجلسة، حدّث الصفحة.", 403)
        return sess, guild, None

    def status_pill(p, guild, kind) -> str:
        if kind not in READY:
            return '<span class="pill soon">قريباً</span>'
        if p and p["message_id"]:
            ch = guild.get_channel(p["channel_id"])
            return f'<span class="pill on">✅ منشورة في #{e(ch.name if ch else "محذوف")}</span>'
        return '<span class="pill">⚪ غير منشورة</span>'

    # ---------- الصفحة الرئيسية: 6 مربعات ----------
    @app.get("/g/{gid}/panels")
    async def p_home(request: Request, gid: int):
        sess, guild, deny = await pguard(request, gid)
        if deny:
            return deny
        boxes = ""
        for kind, (icon, title) in KINDS.items():
            p = await cog.get(gid, kind)
            boxes += (f'<div class="card pc"><div class="ic">{icon}</div><h3>{title}</h3>'
                      f'<p>{e(DESC[kind])}</p>{status_pill(p, guild, kind)}'
                      f'<a class="btn sm" href="/g/{gid}/panels/{kind}">تعديل</a></div>')
        body = (f'<style>{PCSS}</style>'
                f'<div class="row"><h1>🧩 اللوحات</h1><a class="btn alt sm" href="/g/{gid}">رجوع</a></div>'
                f'<div class="pgrid">{boxes}</div>')
        return D.app_page(sess, "اللوحات", body)

    # ---------- صفحة لوحة واحدة ----------
    @app.get("/g/{gid}/panels/{kind}")
    async def p_one(request: Request, gid: int, kind: str):
        if kind not in KINDS:
            return RedirectResponse(f"/g/{gid}/panels")
        sess, guild, deny = await pguard(request, gid)
        if deny:
            return deny
        icon, title = KINDS[kind]
        p = await cog.get(gid, kind)
        back = f'<a class="btn alt sm" href="/g/{gid}/panels">رجوع</a>'
        head = f'<div class="row"><h1>{icon} {title}</h1>{back}</div>'
        if kind not in READY:
            body = (head + '<div class="card empty">🔜 قريباً إن شاء الله</div>')
            return D.app_page(sess, title, body)

        chans = "".join(f'<option value="{c.id}">#{e(c.name)}</option>' for c in guild.text_channels)
        body = (head
                + f'<div class="card"><div class="muted">{e(DESC[kind])}</div>'
                  f'<div style="margin-top:8px">{status_pill(p, guild, kind)}</div>'
                  f'<a class="btn alt sm" style="margin-top:12px" href="/g/{gid}/tickets">✏️ تعديل محتوى التكت</a></div>'
                + '<div class="card"><h3>📤 النشر</h3>'
                  '<div class="muted">النشر يحذف النسخة القديمة من الروم ويرسل الجديدة.</div>'
                  f'<div class="acts"><select id="ch"><option value="0">— اختر الروم —</option>{chans}</select>'
                  '<button class="btn sm" id="pub" type="button">📤 نشر</button></div></div>'
                + '<div class="card"><h3>🗑️ حذف</h3>'
                  '<div class="muted">يحذف اللوحة ورسالتها من الروم. تقدر تسوي غيرها بعدين.</div>'
                  '<div class="acts"><button class="btn alt sm" id="del" type="button">حذف اللوحة</button></div></div>')
        init = {"gid": str(gid), "csrf": sess["csrf"], "kind": kind}
        js = ("<script>(function(){var S=" + D.json_for_script(init) + ";"
              "function api(u,b){return fetch(u,{method:'POST',credentials:'same-origin',"
              "headers:{'X-CSRF':S.csrf,'Content-Type':'application/json'},body:JSON.stringify(b||{})})"
              ".then(function(r){return r.json()}).catch(function(){return {ok:false,error:'تعذر الاتصال بالسيرفر.'}})}"
              "function done(r){if(r.ok){alert(r.message||'تم');location.reload()}else alert(r.error||'صار خطأ')}"
              "document.getElementById('pub').onclick=function(){var c=document.getElementById('ch').value;"
              "if(!c||c==='0'){alert('اختر الروم أول');return}"
              "api('/api/'+S.gid+'/panels/'+S.kind+'/publish',{channel_id:c}).then(done)};"
              "document.getElementById('del').onclick=function(){"
              "if(!confirm('تحذف اللوحة؟ إذا كانت منشورة بتنحذف رسالتها من الروم.'))return;"
              "api('/api/'+S.gid+'/panels/'+S.kind+'/delete').then(done)};"
              "})();</script>")
        return D.app_page(sess, title, body + js)

    # ---------- الواجهات ----------
    @app.post("/api/{gid}/panels/{kind}/publish")
    async def p_publish(request: Request, gid: int, kind: str):
        sess, guild, deny = await jguard(request, gid)
        if deny:
            return deny
        if kind not in KINDS:
            return jerr("نوع اللوحة غير معروف.")
        d = await D.read_json(request) or {}
        err = await cog.publish(guild, kind, _i(d.get("channel_id")))
        if err:
            return jerr(err)
        return JSONResponse({"ok": True, "message": "✅ تم نشر اللوحة"})

    @app.post("/api/{gid}/panels/{kind}/delete")
    async def p_delete(request: Request, gid: int, kind: str):
        sess, guild, deny = await jguard(request, gid)
        if deny:
            return deny
        if kind not in KINDS:
            return jerr("نوع اللوحة غير معروف.")
        await cog.delete(guild, kind)
        return JSONResponse({"ok": True, "message": "🗑️ انحذفت اللوحة"})
