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
    sent_ts REAL DEFAULT 0, created_ts REAL NOT NULL, data TEXT NOT NULL DEFAULT '{}');
CREATE INDEX IF NOT EXISTS panels_g ON panels (guild_id, id);
"""

KINDS = {
    "ticket": ("🎫", "لوحة التكت"),
    "rules": ("📜", "لوحة القوانين"),
    "suggest": ("💡", "لوحة الاقتراحات"),
    "rating": ("⭐", "لوحة التقييم"),
    "announce": ("📢", "لوحة الإعلانات"),
    "info": ("ℹ️", "لوحة معلومات السيرفر"),
}
READY = {"ticket"}
MAX_PANELS = 30

PCSS = """
.pill{font-size:12px;padding:3px 10px;border-radius:20px;border:1px solid #c8a45d55;color:#b8a98e;display:inline-block}
.pill.on{background:#12351f;border-color:#2c6b45;color:#9be8b3}
.pc{margin-bottom:14px}
.pch{display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:8px}
.pch b{font-size:17px;color:#fff2cf}
.acts{display:flex;gap:8px;flex-wrap:wrap;margin-top:10px}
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
    async def rows(self, gid: int) -> list:
        cur = await self.bot.db.conn.execute(
            "SELECT * FROM panels WHERE guild_id = ? ORDER BY id", (gid,))
        return [dict(r) for r in await cur.fetchall()]

    async def get(self, gid: int, pid: int):
        cur = await self.bot.db.conn.execute(
            "SELECT * FROM panels WHERE guild_id = ? AND id = ?", (gid, pid))
        row = await cur.fetchone()
        return dict(row) if row else None

    async def count(self, gid: int) -> int:
        cur = await self.bot.db.conn.execute("SELECT COUNT(*) FROM panels WHERE guild_id = ?", (gid,))
        return (await cur.fetchone())[0]

    # ---------- النشر ----------
    async def remove_message(self, guild: discord.Guild, p: dict):
        if not p["message_id"] or not p["channel_id"]:
            return
        ch = guild.get_channel(p["channel_id"])
        if ch is None:
            return
        try:
            await ch.get_partial_message(p["message_id"]).delete()
        except discord.HTTPException:
            pass

    async def publish(self, guild: discord.Guild, p: dict, channel_id: int) -> str | None:
        channel = guild.get_channel(channel_id)
        if not isinstance(channel, discord.TextChannel):
            return "اختر روم نصي صحيح."
        perms = channel.permissions_for(guild.me)
        if not (perms.view_channel and perms.send_messages and perms.embed_links):
            return "البوت ما عنده صلاحية الإرسال أو الـ Embed في هذا الروم."
        if p["kind"] not in READY:
            return "هذا النوع من اللوحات ما انفتح بعد."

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

    def card(p: dict, guild, channels: str) -> str:
        icon, label = KINDS.get(p["kind"], ("•", p["kind"]))
        if p["message_id"]:
            ch = guild.get_channel(p["channel_id"])
            pill = f'<span class="pill on">✅ منشورة في #{e(ch.name if ch else "محذوف")}</span>'
        else:
            pill = '<span class="pill">⚪ غير منشورة</span>'
        note = ('<div class="muted">محتوى هذه اللوحة يتعدل من <a href="/g/%d/tickets" style="color:#e8cf9a;text-decoration:underline">إعدادات التكتات</a></div>'
                % guild.id) if p["kind"] == "ticket" else ""
        ready = p["kind"] in READY
        pub = (f'<select data-ch="{p["id"]}"><option value="0">— اختر الروم —</option>{channels}</select>'
               f'<button class="btn sm" data-pub="{p["id"]}" {"" if ready else "disabled"}>📤 نشر</button>')
        return (f'<div class="card pc"><div class="pch"><b>{icon} {e(p["name"])}</b>{pill}</div>'
                f'<div class="muted">{label}</div>{note}'
                f'<div class="acts">{pub}</div>'
                f'<div class="acts"><button class="btn alt sm" data-copy="{p["id"]}">📄 نسخة</button>'
                f'<button class="btn alt sm" data-del="{p["id"]}">🗑️ حذف</button></div></div>')

    # ---------- الصفحة ----------
    @app.get("/g/{gid}/panels")
    async def p_page(request: Request, gid: int):
        sess, guild, deny = await pguard(request, gid)
        if deny:
            return deny
        rows = await cog.rows(gid)
        chans = "".join(f'<option value="{c.id}">#{e(c.name)}</option>' for c in guild.text_channels)
        kinds = "".join(
            f'<option value="{k}"{"" if k in READY else " disabled"}>{v[0]} {v[1]}{"" if k in READY else " (قريباً)"}</option>'
            for k, v in KINDS.items())
        create = ('<div class="card"><h3>➕ لوحة جديدة</h3>'
                  '<label>اسم اللوحة</label><input id="pname" maxlength="60" placeholder="مثال: تكت الدعم الفني">'
                  f'<label>نوع اللوحة</label><select id="pkind">{kinds}</select>'
                  '<br><br><button class="btn wide" id="create" type="button">إنشاء اللوحة</button></div>')
        cards = "".join(card(p, guild, chans) for p in rows) or '<div class="card empty">📭 ما فيه لوحات للحين</div>'
        init = {"gid": str(gid), "csrf": sess["csrf"]}
        js = ("<script>(function(){var S=" + D.json_for_script(init) + ";"
              "function api(m,u,b){var o={method:m,credentials:'same-origin',headers:{'X-CSRF':S.csrf}};"
              "if(b!==undefined){o.headers['Content-Type']='application/json';o.body=JSON.stringify(b)}"
              "return fetch(u,o).then(function(r){return r.json()}).catch(function(){return {ok:false,error:'تعذر الاتصال بالسيرفر.'}})}"
              "function done(r){if(r.ok){if(r.message)alert(r.message);location.reload()}else alert(r.error||'صار خطأ')}"
              "document.getElementById('create').onclick=function(){var n=document.getElementById('pname').value.trim(),"
              "k=document.getElementById('pkind').value;if(!n){alert('اكتب اسم اللوحة');return}"
              "api('POST','/api/'+S.gid+'/panels/create',{name:n,kind:k}).then(done)};"
              "document.querySelectorAll('[data-pub]').forEach(function(b){b.onclick=function(){"
              "var id=b.getAttribute('data-pub'),c=document.querySelector('[data-ch=\"'+id+'\"]').value;"
              "if(!c||c==='0'){alert('اختر الروم أول');return}b.disabled=true;"
              "api('POST','/api/'+S.gid+'/panels/'+id+'/publish',{channel_id:c}).then(function(r){b.disabled=false;done(r)})}});"
              "document.querySelectorAll('[data-copy]').forEach(function(b){b.onclick=function(){"
              "api('POST','/api/'+S.gid+'/panels/'+b.getAttribute('data-copy')+'/copy',{}).then(done)}});"
              "document.querySelectorAll('[data-del]').forEach(function(b){b.onclick=function(){"
              "if(!confirm('تحذف اللوحة؟ إذا كانت منشورة بتنحذف رسالتها من الروم.'))return;"
              "api('POST','/api/'+S.gid+'/panels/'+b.getAttribute('data-del')+'/delete',{}).then(done)}});"
              "})();</script>")
        body = (f'<div class="row"><h1>🧩 اللوحات</h1><a class="btn alt sm" href="/g/{gid}">رجوع</a></div>'
                f'<p class="muted">{e(guild.name)} • OITSHR • {len(rows)} / {MAX_PANELS}</p>'
                f'<style>{PCSS}</style>{create}{cards}{js}')
        return D.app_page(sess, "OITSHR | اللوحات", body)

    # ---------- الواجهات ----------
    @app.post("/api/{gid}/panels/create")
    async def p_create(request: Request, gid: int):
        sess, guild, deny = await jguard(request, gid)
        if deny:
            return deny
        d = await D.read_json(request) or {}
        name = str(d.get("name", "")).strip()[:60]
        kind = str(d.get("kind", ""))
        if not name:
            return jerr("اكتب اسم اللوحة.")
        if kind not in KINDS:
            return jerr("نوع اللوحة غير معروف.")
        if kind not in READY:
            return jerr("هذا النوع ما انفتح بعد.")
        if await cog.count(gid) >= MAX_PANELS:
            return jerr(f"وصلت الحد الأقصى ({MAX_PANELS} لوحة).")
        await bot.db.conn.execute(
            "INSERT INTO panels (guild_id, kind, name, created_ts) VALUES (?, ?, ?, ?)",
            (gid, kind, name, time.time()))
        await bot.db.conn.commit()
        return JSONResponse({"ok": True, "message": "✅ تم إنشاء اللوحة"})

    @app.post("/api/{gid}/panels/{pid}/publish")
    async def p_publish(request: Request, gid: int, pid: int):
        sess, guild, deny = await jguard(request, gid)
        if deny:
            return deny
        p = await cog.get(gid, pid)
        if not p:
            return jerr("اللوحة مو موجودة.", 404)
        d = await D.read_json(request) or {}
        err = await cog.publish(guild, p, _i(d.get("channel_id")))
        if err:
            return jerr(err)
        return JSONResponse({"ok": True, "message": "✅ تم نشر اللوحة"})

    @app.post("/api/{gid}/panels/{pid}/copy")
    async def p_copy(request: Request, gid: int, pid: int):
        sess, guild, deny = await jguard(request, gid)
        if deny:
            return deny
        p = await cog.get(gid, pid)
        if not p:
            return jerr("اللوحة مو موجودة.", 404)
        if await cog.count(gid) >= MAX_PANELS:
            return jerr(f"وصلت الحد الأقصى ({MAX_PANELS} لوحة).")
        await bot.db.conn.execute(
            "INSERT INTO panels (guild_id, kind, name, data, created_ts) VALUES (?, ?, ?, ?, ?)",
            (gid, p["kind"], (p["name"] + " (نسخة)")[:60], p["data"], time.time()))
        await bot.db.conn.commit()
        return JSONResponse({"ok": True, "message": "✅ تم نسخ اللوحة"})

    @app.post("/api/{gid}/panels/{pid}/delete")
    async def p_delete(request: Request, gid: int, pid: int):
        sess, guild, deny = await jguard(request, gid)
        if deny:
            return deny
        p = await cog.get(gid, pid)
        if not p:
            return jerr("اللوحة مو موجودة.", 404)
        await cog.remove_message(guild, p)
        await bot.db.conn.execute("DELETE FROM panels WHERE id = ? AND guild_id = ?", (pid, gid))
        await bot.db.conn.commit()
        return JSONResponse({"ok": True, "message": "🗑️ انحذفت اللوحة"})
