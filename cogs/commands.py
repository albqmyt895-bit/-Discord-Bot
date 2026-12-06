import asyncio
import json
import logging
import random
import re
from datetime import timedelta

import discord
from discord import app_commands
from discord.ext import commands

log = logging.getLogger("bot")
RED = 0xA30D26

SQL = """
CREATE TABLE IF NOT EXISTS cmd_settings (guild_id INTEGER PRIMARY KEY, data TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS kv (k TEXT PRIMARY KEY, v TEXT);
CREATE TABLE IF NOT EXISTS jailed (
    guild_id INTEGER NOT NULL, user_id INTEGER NOT NULL,
    roles TEXT NOT NULL, mod_id INTEGER, reason TEXT,
    PRIMARY KEY (guild_id, user_id)
);
"""

# (الاسم, الإيموجي, العنوان, الصلاحية الافتراضية, الاستخدام, الشرح)
CATALOG = {
    "admin": {
        "word": "الأوامر الإدارية", "icon": "🛡️",
        "about": "طرد، حظر، كتم، سجن وفك العقوبات",
        "items": [
            ("kick", "👢", "طرد", "kick_members", "/kick member [reason]",
             "يطرد العضو من السيرفر ويوصله سبب الطرد برسالة خاصة. يقدر يرجع إذا جاه رابط دعوة، فمناسب للمخالفات البسيطة."),
            ("ban", "🔨", "حظر", "ban_members", "/ban member [reason] [delete_days]",
             "يحظر العضو نهائياً ولا يقدر يرجع إلا إذا انفك عنه الحظر. تقدر تحذف رسائله من آخر 7 أيام."),
            ("unban", "✅", "فك الحظر", "ban_members", "/unban user [reason]",
             "يفك الحظر عن عضو محظور. اكتب اسمه أو الآيدي وتطلع لك قائمة المحظورين تختار منها."),
            ("timeout", "🔇", "كتم مؤقت", "moderate_members", "/timeout member duration [reason]",
             "يكتم العضو فلا يكتب ولا يتكلم لين تخلص المدة. المدة بصيغة سهلة: 10m دقايق، 2h ساعات، 1d أيام (الحد الأقصى 28 يوم)."),
            ("untimeout", "🔊", "فك الكتم", "moderate_members", "/untimeout member",
             "يفك الكتم عن العضو قبل ما تخلص مدته."),
            ("jail", "⛓️", "سجن", "manage_roles", "/jail member [reason]",
             "يسجن العضو: يسحب كل رتبه وصلاحياته ويعطيه رتبة السجن، فما يشوف إلا روم السجن. رتبه تنحفظ وترجع له لما تفكه."),
            ("unjail", "🔓", "فك السجن", "manage_roles", "/unjail member",
             "يفك سجن العضو ويرجع له كل رتبه اللي انسحبت منه."),
        ],
    },
    "normal": {
        "word": "الأوامر العادية", "icon": "🧰",
        "about": "حذف الرسائل، قفل وفتح الروم وغيرها",
        "items": [
            ("clear", "🧹", "حذف", "manage_messages", "/clear amount [member]",
             "يحذف عدد من الرسائل من الروم (من 1 إلى 100). تقدر تحدد عضو معين فيحذف رسائله بس."),
            ("lock", "🔒", "قفل الروم", "manage_channels", "/lock [channel]",
             "يقفل الروم فما أحد يكتب فيه إلا الرتبة اللي تحددها هنا (والأدمن). تقدر تقفل روم ثاني بدل الحالي."),
            ("unlock", "🔓", "فتح الروم", "manage_channels", "/unlock [channel]",
             "يفتح الروم المقفول ويرجع الكتابة للجميع."),
            ("slowmode", "🐢", "وضع البطيء", "manage_channels", "/slowmode seconds [channel]",
             "يحط وقت انتظار بين رسائل كل عضو في الروم. اكتب 0 لإيقافه (الحد الأقصى 6 ساعات)."),
            ("announce", "📢", "إعلان", "manage_messages", "/announce channel title text",
             "يرسل إعلان بشكل بانل أنيق في الروم اللي تختاره، بدون ما ينمنشن الكل."),
        ],
    },
    "sub": {
        "word": "الأوامر الفرعية", "icon": "✨",
        "about": "أوامر خفيفة يحتاجها الكل",
        "items": [
            ("help", "📖", "المساعدة", "", "/help",
             "يعرض قائمة الأوامر المفعّلة اللي تقدر تستخدمها."),
            ("ping", "🏓", "سرعة البوت", "", "/ping", "يعرف لك سرعة استجابة البوت."),
            ("avatar", "🖼️", "الصورة الشخصية", "", "/avatar [member]",
             "يعرض صورة حسابك أو حساب أي عضو بحجم كبير."),
            ("userinfo", "👤", "معلومات عضو", "", "/userinfo [member]",
             "يعرض معلومات العضو: عمر الحساب، تاريخ دخوله السيرفر، ورتبه."),
            ("serverinfo", "🏰", "معلومات السيرفر", "", "/serverinfo",
             "يعرض معلومات السيرفر: المالك، عدد الأعضاء والرومات والرتب."),
            ("roll", "🎲", "نرد", "", "/roll [sides]",
             "يرمي نرد ويطلع لك رقم عشوائي (الافتراضي 6 أوجه)."),
            ("coin", "🪙", "صورة أو كتابة", "", "/coin", "يرمي عملة ويقولك صورة أو كتابة."),
            ("poll", "📊", "تصويت", "", "/poll question option1 option2 [option3] [option4]",
             "يسوي تصويت سريع بالتفاعلات، من 2 إلى 4 اختيارات."),
        ],
    },
}
ITEMS = {}
for _cat, _c in CATALOG.items():
    for _n, _ic, _t, _p, _u, _i in _c["items"]:
        ITEMS[_n] = {"cat": _cat, "icon": _ic, "title": _t, "perm": _p, "usage": _u, "info": _i}

PERM_AR = {"kick_members": "الطرد", "ban_members": "الحظر", "moderate_members": "كتم الأعضاء",
           "manage_roles": "إدارة الرتب", "manage_messages": "إدارة الرسائل",
           "manage_channels": "إدارة الرومات"}
UNITS = {"m": 60, "h": 3600, "d": 86400, "w": 604800}
NUMS = ["1️⃣", "2️⃣", "3️⃣", "4️⃣"]


# ================= أدوات =================
def _i(v) -> int:
    try:
        return int(v)
    except (TypeError, ValueError):
        return 0


def norm(d) -> dict:
    d = d if isinstance(d, dict) else {}
    cm = d.get("cmds") if isinstance(d.get("cmds"), dict) else {}
    out = {"cmds": {}}
    for n in ITEMS:
        o = cm.get(n) if isinstance(cm.get(n), dict) else {}
        out["cmds"][n] = {"role": _i(o.get("role")), "synced": bool(o.get("synced"))}
    j = d.get("jail") if isinstance(d.get("jail"), dict) else {}
    out["jail"] = {"channel_id": _i(j.get("channel_id")), "role_id": _i(j.get("role_id"))}
    lk = d.get("lock") if isinstance(d.get("lock"), dict) else {}
    out["lock"] = {"talk_role": _i(lk.get("talk_role"))}
    return out


def strify(cfg: dict) -> dict:
    return {
        "cmds": {n: {"role": str(c["role"]), "synced": c["synced"]} for n, c in cfg["cmds"].items()},
        "jail": {k: str(v) for k, v in cfg["jail"].items()},
        "lock": {k: str(v) for k, v in cfg["lock"].items()},
    }


def parse_duration(text: str) -> timedelta | None:
    text = text.lower().replace(" ", "")
    if not re.fullmatch(r"(?:\d+[mhdw])+", text):
        return None
    secs = sum(int(n) * UNITS[u] for n, u in re.findall(r"(\d+)([mhdw])", text))
    td = timedelta(seconds=secs)
    return td if timedelta(0) < td <= timedelta(days=28) else None


def fmt_duration(td: timedelta) -> str:
    s, parts = int(td.total_seconds()), []
    for name, sec in (("يوم", 86400), ("ساعة", 3600), ("دقيقة", 60)):
        if s >= sec:
            n, s = divmod(s, sec)
            parts.append(f"{n} {name}")
    return " و".join(parts)


def can_act(i: discord.Interaction, t: discord.Member) -> str | None:
    g = i.guild
    if t.id == i.user.id:
        return "❌ ما تقدر تنفذها على نفسك."
    if t.id == g.me.id:
        return "❌ ما أقدر أنفذها على نفسي 😅"
    if t.id == g.owner_id:
        return "❌ ما تقدر تنفذها على مالك السيرفر."
    if i.user.id != g.owner_id and t.top_role >= i.user.top_role:
        return "❌ رتبة العضو أعلى منك أو تساويك."
    if t.top_role >= g.me.top_role:
        return "❌ رتبة العضو أعلى من رتبة البوت."
    return None


async def dm(user, text: str):
    try:
        await user.send(text)
    except (discord.Forbidden, discord.HTTPException):
        pass


def card(title: str, desc: str = "", color: int = RED) -> discord.Embed:
    return discord.Embed(title=title, description=desc or None, color=color)


async def reset_ow(ch, target, *names):
    ow = ch.overwrites_for(target)
    for n in names:
        setattr(ow, n, None)
    await ch.set_permissions(target, overwrite=None if ow.is_empty() else ow)


# ================= الكوج =================
class Commands(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.registry: dict = {}
        self.sync_lock = asyncio.Lock()
        self.tasks: set = set()
        self.ready = False

    async def cog_load(self):
        await self.bot.db.conn.executescript(SQL)
        await self.bot.db.conn.commit()
        self.bot.tree.on_error = self.on_error
        web = getattr(self.bot, "web", None)
        if web is not None:
            register_web(web, self)

    def spawn(self, coro):
        t = asyncio.create_task(coro)
        self.tasks.add(t)
        t.add_done_callback(self.tasks.discard)

    # ---------- التخزين ----------
    async def load(self, gid: int) -> dict:
        cur = await self.bot.db.conn.execute(
            "SELECT data FROM cmd_settings WHERE guild_id = ?", (gid,))
        row = await cur.fetchone()
        data = {}
        if row:
            try:
                data = json.loads(row["data"])
            except ValueError:
                data = {}
        return norm(data)

    async def save(self, gid: int, cfg: dict):
        await self.bot.db.conn.execute(
            "INSERT INTO cmd_settings (guild_id, data) VALUES (?, ?) "
            "ON CONFLICT(guild_id) DO UPDATE SET data = excluded.data",
            (gid, json.dumps(cfg, ensure_ascii=False)))
        await self.bot.db.conn.commit()

    async def get_paused(self) -> bool:
        cur = await self.bot.db.conn.execute("SELECT v FROM kv WHERE k = 'sync_paused'")
        row = await cur.fetchone()
        return bool(row and row["v"] == "1")

    async def set_paused(self, v: bool):
        await self.bot.db.conn.execute(
            "INSERT INTO kv (k, v) VALUES ('sync_paused', ?) "
            "ON CONFLICT(k) DO UPDATE SET v = excluded.v", ("1" if v else "0",))
        await self.bot.db.conn.commit()

    # ---------- المزامنة ----------
    def build(self, guild: discord.Guild, cfg: dict):
        tree = self.bot.tree
        tree.clear_commands(guild=guild)
        for name, c in cfg["cmds"].items():
            if c["synced"] and name in self.registry:
                tree.add_command(self.registry[name], guild=guild)

    async def sync_guild(self, guild: discord.Guild, cfg: dict) -> str | None:
        async with self.sync_lock:
            self.build(guild, cfg)
            try:
                await self.bot.tree.sync(guild=guild)
            except discord.Forbidden:
                self.build(guild, await self.load(guild.id))
                return ("ما قدرت أزامن: البوت لازم يكون مضاف بصلاحية applications.commands. "
                        "أعد إضافته من زر «إضافة البوت» في اللوحة.")
            except (discord.HTTPException, app_commands.AppCommandError) as ex:
                self.build(guild, await self.load(guild.id))
                return f"فشلت المزامنة ({getattr(ex, 'status', 'خطأ')}). جرب بعد شوي."
        return None

    @commands.Cog.listener()
    async def on_ready(self):
        if self.ready:
            return
        self.ready = True
        for g in self.bot.guilds:
            self.build(g, await self.load(g.id))

    @commands.Cog.listener()
    async def on_guild_join(self, guild: discord.Guild):
        self.build(guild, await self.load(guild.id))

    # ---------- الصلاحيات ----------
    def allowed(self, member: discord.Member, name: str, cfg: dict) -> bool:
        if member.guild_permissions.administrator:
            return True
        role = cfg["cmds"][name]["role"]
        if role:
            return any(r.id == role for r in member.roles)
        perm = ITEMS[name]["perm"]
        return True if not perm else getattr(member.guild_permissions, perm, False)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        name = interaction.command.name if interaction.command else ""
        if name not in ITEMS:
            return True
        if interaction.guild is None:
            await interaction.response.send_message("❌ الأوامر داخل السيرفرات فقط.", ephemeral=True)
            return False
        cfg = await self.load(interaction.guild.id)
        if self.allowed(interaction.user, name, cfg):
            return True
        await interaction.response.send_message("❌ ما عندك صلاحية تستخدم هذا الأمر.", ephemeral=True)
        return False

    async def on_error(self, interaction: discord.Interaction, error: app_commands.AppCommandError):
        if isinstance(error, (app_commands.CheckFailure, app_commands.CommandNotFound)):
            return
        orig = getattr(error, "original", error)
        if isinstance(orig, discord.Forbidden):
            msg = "❌ ما أقدر أنفذ الأمر، تأكد من صلاحيات البوت وإن رتبته أعلى."
        else:
            log.error("خطأ في أمر", exc_info=error)
            msg = "⚠️ صار خطأ غير متوقع."
        try:
            if interaction.response.is_done():
                await interaction.followup.send(msg, ephemeral=True)
            else:
                await interaction.response.send_message(msg, ephemeral=True)
        except discord.HTTPException:
            pass

    # ================= الأوامر الإدارية =================
    @app_commands.command(name="kick", description="طرد عضو من السيرفر")
    @app_commands.describe(member="العضو", reason="السبب")
    async def cmd_kick(self, i: discord.Interaction, member: discord.Member, reason: str = "بدون سبب"):
        if err := can_act(i, member):
            return await i.response.send_message(err, ephemeral=True)
        await dm(member, f"👢 تم طردك من **{i.guild.name}**\nالسبب: {reason}")
        await member.kick(reason=f"{i.user}: {reason}")
        await i.response.send_message(embed=card("👢 تم الطرد", f"{member.mention}\nالسبب: {reason}", 0xE67E22))

    @app_commands.command(name="ban", description="حظر عضو من السيرفر")
    @app_commands.describe(member="العضو", reason="السبب", delete_days="حذف رسائله من آخر كم يوم (0-7)")
    async def cmd_ban(self, i: discord.Interaction, member: discord.Member,
                      reason: str = "بدون سبب", delete_days: app_commands.Range[int, 0, 7] = 0):
        if err := can_act(i, member):
            return await i.response.send_message(err, ephemeral=True)
        await dm(member, f"🔨 تم حظرك من **{i.guild.name}**\nالسبب: {reason}")
        await member.ban(reason=f"{i.user}: {reason}", delete_message_seconds=delete_days * 86400)
        await i.response.send_message(embed=card("🔨 تم الحظر", f"{member.mention}\nالسبب: {reason}", 0xE74C3C))

    @app_commands.command(name="unban", description="فك الحظر عن عضو")
    @app_commands.describe(user="اكتب اسم المحظور أو الآيدي", reason="السبب")
    async def cmd_unban(self, i: discord.Interaction, user: str, reason: str = "بدون سبب"):
        try:
            entry = await i.guild.fetch_ban(discord.Object(id=int(user)))
        except (ValueError, discord.NotFound):
            return await i.response.send_message("❌ الآيدي غلط أو العضو مو محظور.", ephemeral=True)
        await i.guild.unban(entry.user, reason=f"{i.user}: {reason}")
        await i.response.send_message(embed=card("✅ تم فك الحظر", f"**{entry.user}**", 0x2ECC71))

    @cmd_unban.autocomplete("user")
    async def unban_ac(self, i: discord.Interaction, current: str):
        cfg = await self.load(i.guild.id)
        if not self.allowed(i.user, "unban", cfg):
            return []
        out = []
        try:
            async for b in i.guild.bans(limit=200):
                n = str(b.user)
                if current.lower() in n.lower() or current in str(b.user.id):
                    out.append(app_commands.Choice(name=n[:100], value=str(b.user.id)))
                    if len(out) >= 25:
                        break
        except discord.HTTPException:
            pass
        return out

    @app_commands.command(name="timeout", description="كتم عضو مؤقتاً")
    @app_commands.describe(member="العضو", duration="المدة: 10m أو 2h أو 1d", reason="السبب")
    async def cmd_timeout(self, i: discord.Interaction, member: discord.Member,
                          duration: str, reason: str = "بدون سبب"):
        if err := can_act(i, member):
            return await i.response.send_message(err, ephemeral=True)
        td = parse_duration(duration)
        if td is None:
            return await i.response.send_message(
                "❌ المدة غلط. أمثلة: `10m` `2h` `1d` `1d12h` (الحد الأقصى 28 يوم)", ephemeral=True)
        await member.timeout(td, reason=f"{i.user}: {reason}")
        text = fmt_duration(td)
        await dm(member, f"🔇 تم كتمك في **{i.guild.name}** لمدة {text}\nالسبب: {reason}")
        await i.response.send_message(embed=card("🔇 تم الكتم", f"{member.mention} لمدة {text}\nالسبب: {reason}", 0xF1C40F))

    @app_commands.command(name="untimeout", description="فك الكتم عن عضو")
    @app_commands.describe(member="العضو")
    async def cmd_untimeout(self, i: discord.Interaction, member: discord.Member):
        if err := can_act(i, member):
            return await i.response.send_message(err, ephemeral=True)
        if not member.is_timed_out():
            return await i.response.send_message("❌ العضو مو مكتوم.", ephemeral=True)
        await member.timeout(None, reason=f"{i.user}")
        await i.response.send_message(embed=card("🔊 تم فك الكتم", member.mention, 0x2ECC71))

    # ---------- السجن ----------
    @app_commands.command(name="jail", description="سجن عضو (يسحب رتبه ويحصره في روم السجن)")
    @app_commands.describe(member="العضو", reason="السبب")
    async def cmd_jail(self, i: discord.Interaction, member: discord.Member, reason: str = "بدون سبب"):
        g = i.guild
        cfg = await self.load(g.id)
        role = g.get_role(cfg["jail"]["role_id"]) if cfg["jail"]["role_id"] else None
        ch = g.get_channel(cfg["jail"]["channel_id"]) if cfg["jail"]["channel_id"] else None
        if role is None or ch is None:
            return await i.response.send_message(
                "❌ حدد روم السجن ورتبة السجن من لوحة التحكم أول.", ephemeral=True)
        if err := can_act(i, member):
            return await i.response.send_message(err, ephemeral=True)
        if role >= g.me.top_role:
            return await i.response.send_message("❌ رتبة السجن أعلى من رتبة البوت.", ephemeral=True)
        if role in member.roles:
            return await i.response.send_message("❌ العضو مسجون من قبل.", ephemeral=True)
        await i.response.defer()
        keep = [r for r in member.roles if not r.is_default() and (r.managed or r >= g.me.top_role)]
        saved = [r.id for r in member.roles
                 if not r.is_default() and not r.managed and r < g.me.top_role]
        await member.edit(roles=keep + [role], reason=f"سجن بواسطة {i.user}: {reason}")
        await self.bot.db.conn.execute(
            "INSERT INTO jailed (guild_id, user_id, roles, mod_id, reason) VALUES (?, ?, ?, ?, ?) "
            "ON CONFLICT(guild_id, user_id) DO UPDATE SET roles = excluded.roles, "
            "mod_id = excluded.mod_id, reason = excluded.reason",
            (g.id, member.id, json.dumps(saved), i.user.id, reason))
        await self.bot.db.conn.commit()
        if isinstance(ch, discord.TextChannel):
            try:
                await ch.send(f"⛓️ {member.mention} انسجنت بواسطة {i.user.mention}\nالسبب: {reason}",
                              allowed_mentions=discord.AllowedMentions(users=[member]))
            except discord.HTTPException:
                pass
        await dm(member, f"⛓️ تم سجنك في **{g.name}**\nالسبب: {reason}")
        await i.followup.send(embed=card("⛓️ تم السجن", f"{member.mention}\nالسبب: {reason}", 0x7C0B20))

    @app_commands.command(name="unjail", description="فك سجن عضو وإرجاع رتبه")
    @app_commands.describe(member="العضو")
    async def cmd_unjail(self, i: discord.Interaction, member: discord.Member):
        g = i.guild
        cfg = await self.load(g.id)
        role = g.get_role(cfg["jail"]["role_id"]) if cfg["jail"]["role_id"] else None
        cur = await self.bot.db.conn.execute(
            "SELECT roles FROM jailed WHERE guild_id = ? AND user_id = ?", (g.id, member.id))
        row = await cur.fetchone()
        if row is None and (role is None or role not in member.roles):
            return await i.response.send_message("❌ العضو مو مسجون.", ephemeral=True)
        if err := can_act(i, member):
            return await i.response.send_message(err, ephemeral=True)
        await i.response.defer()
        saved = json.loads(row["roles"]) if row else []
        back = [g.get_role(r) for r in saved]
        back = [r for r in back if r and not r.managed and r < g.me.top_role]
        now = [r for r in member.roles if not r.is_default() and (role is None or r.id != role.id)]
        final = list({r.id: r for r in now + back}.values())
        await member.edit(roles=final, reason=f"فك سجن بواسطة {i.user}")
        await self.bot.db.conn.execute(
            "DELETE FROM jailed WHERE guild_id = ? AND user_id = ?", (g.id, member.id))
        await self.bot.db.conn.commit()
        await i.followup.send(embed=card("🔓 تم فك السجن", f"{member.mention} ورجعت له رتبه", 0x2ECC71))

    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member):
        if member.bot:
            return
        cur = await self.bot.db.conn.execute(
            "SELECT 1 FROM jailed WHERE guild_id = ? AND user_id = ?", (member.guild.id, member.id))
        if await cur.fetchone() is None:
            return
        cfg = await self.load(member.guild.id)
        role = member.guild.get_role(cfg["jail"]["role_id"]) if cfg["jail"]["role_id"] else None
        if role and role < member.guild.me.top_role:
            try:
                await member.add_roles(role, reason="رجع للسجن (طلع ودخل وهو مسجون)")
            except discord.HTTPException:
                pass

    async def apply_jail_perms(self, guild: discord.Guild, role: discord.Role, jail_ch):
        try:
            await jail_ch.set_permissions(role, view_channel=True, send_messages=True,
                                          read_message_history=True, reason="إعداد السجن")
            for ch in guild.channels:
                if ch.id == jail_ch.id:
                    continue
                await ch.set_permissions(role, view_channel=False, reason="إعداد السجن")
                await asyncio.sleep(0.5)
        except discord.HTTPException:
            log.exception("فشل ضبط صلاحيات السجن")

    # ================= الأوامر العادية =================
    @app_commands.command(name="clear", description="حذف رسائل من الروم")
    @app_commands.describe(amount="عدد الرسائل (1-100)", member="حذف رسائل عضو معين فقط")
    async def cmd_clear(self, i: discord.Interaction, amount: app_commands.Range[int, 1, 100],
                        member: discord.Member | None = None):
        ch = i.channel
        if not hasattr(ch, "purge"):
            return await i.response.send_message("❌ ما أقدر أحذف في هذا الروم.", ephemeral=True)
        await i.response.defer(ephemeral=True)
        kw = {"check": (lambda m: m.author.id == member.id)} if member else {}
        deleted = await ch.purge(limit=amount, **kw)
        await i.followup.send(f"🧹 تم حذف {len(deleted)} رسالة", ephemeral=True)

    @app_commands.command(name="lock", description="قفل الروم")
    @app_commands.describe(channel="الروم (الافتراضي الحالي)")
    async def cmd_lock(self, i: discord.Interaction, channel: discord.TextChannel | None = None):
        ch = channel or i.channel
        if not isinstance(ch, discord.TextChannel):
            return await i.response.send_message("❌ اختر روم نصي.", ephemeral=True)
        g = i.guild
        if ch.overwrites_for(g.default_role).send_messages is False:
            return await i.response.send_message("❌ الروم مقفول من قبل.", ephemeral=True)
        await i.response.defer()
        cfg = await self.load(g.id)
        await ch.set_permissions(g.me, send_messages=True, reason="قفل الروم")
        talk = g.get_role(cfg["lock"]["talk_role"]) if cfg["lock"]["talk_role"] else None
        if talk:
            await ch.set_permissions(talk, send_messages=True, reason="قفل الروم")
        await ch.set_permissions(g.default_role, send_messages=False, add_reactions=False,
                                 send_messages_in_threads=False, reason=f"قفل بواسطة {i.user}")
        who = f"\nالكتابة متاحة لـ {talk.mention}" if talk else ""
        await i.followup.send(embed=card("🔒 تم قفل الروم", f"{ch.mention}{who}", 0xE74C3C),
                              allowed_mentions=discord.AllowedMentions.none())

    @app_commands.command(name="unlock", description="فتح الروم")
    @app_commands.describe(channel="الروم (الافتراضي الحالي)")
    async def cmd_unlock(self, i: discord.Interaction, channel: discord.TextChannel | None = None):
        ch = channel or i.channel
        if not isinstance(ch, discord.TextChannel):
            return await i.response.send_message("❌ اختر روم نصي.", ephemeral=True)
        g = i.guild
        if ch.overwrites_for(g.default_role).send_messages is not False:
            return await i.response.send_message("❌ الروم مو مقفول.", ephemeral=True)
        await i.response.defer()
        cfg = await self.load(g.id)
        await reset_ow(ch, g.default_role, "send_messages", "add_reactions", "send_messages_in_threads")
        talk = g.get_role(cfg["lock"]["talk_role"]) if cfg["lock"]["talk_role"] else None
        if talk:
            await reset_ow(ch, talk, "send_messages")
        await i.followup.send(embed=card("🔓 تم فتح الروم", ch.mention, 0x2ECC71))

    @app_commands.command(name="slowmode", description="تحديد وقت الانتظار بين الرسائل")
    @app_commands.describe(seconds="الثواني (0 لإيقافه)", channel="الروم (الافتراضي الحالي)")
    async def cmd_slowmode(self, i: discord.Interaction, seconds: app_commands.Range[int, 0, 21600],
                           channel: discord.TextChannel | None = None):
        ch = channel or i.channel
        if not isinstance(ch, discord.TextChannel):
            return await i.response.send_message("❌ اختر روم نصي.", ephemeral=True)
        await ch.edit(slowmode_delay=seconds, reason=f"{i.user}")
        text = "تم إيقاف وضع البطيء" if seconds == 0 else f"وضع البطيء: {seconds} ثانية"
        await i.response.send_message(embed=card("🐢 وضع البطيء", f"{ch.mention}\n{text}"))

    @app_commands.command(name="announce", description="إرسال إعلان بشكل بانل")
    @app_commands.describe(channel="الروم", title="العنوان", text="نص الإعلان")
    async def cmd_announce(self, i: discord.Interaction, channel: discord.TextChannel,
                           title: str, text: str):
        p = channel.permissions_for(i.guild.me)
        if not (p.view_channel and p.send_messages and p.embed_links):
            return await i.response.send_message("❌ البوت ما يقدر يرسل في هذا الروم.", ephemeral=True)
        e = card(title[:256], text[:4000])
        e.set_footer(text=f"بواسطة {i.user.display_name}")
        await channel.send(embed=e, allowed_mentions=discord.AllowedMentions.none())
        await i.response.send_message(f"✅ تم إرسال الإعلان في {channel.mention}", ephemeral=True)

    # ================= الأوامر الفرعية =================
    @app_commands.command(name="help", description="قائمة الأوامر المتاحة لك")
    async def cmd_help(self, i: discord.Interaction):
        cfg = await self.load(i.guild.id)
        e = card("📖 قائمة الأوامر")
        for cat, c in CATALOG.items():
            lines = [f"`/{it[0]}` — {it[2]}" for it in c["items"]
                     if cfg["cmds"][it[0]]["synced"] and self.allowed(i.user, it[0], cfg)]
            if lines:
                e.add_field(name=f"{c['icon']} {c['word']}", value="\n".join(lines), inline=False)
        if not e.fields:
            e.description = "ما فيه أوامر مفعّلة لك حالياً."
        await i.response.send_message(embed=e, ephemeral=True)

    @app_commands.command(name="ping", description="سرعة البوت")
    async def cmd_ping(self, i: discord.Interaction):
        await i.response.send_message(f"🏓 {round(self.bot.latency * 1000)}ms")

    @app_commands.command(name="avatar", description="عرض صورة حساب")
    @app_commands.describe(member="العضو (الافتراضي أنت)")
    async def cmd_avatar(self, i: discord.Interaction, member: discord.Member | None = None):
        m = member or i.user
        e = card(f"🖼️ {m.display_name}")
        e.set_image(url=m.display_avatar.with_size(1024).url)
        await i.response.send_message(embed=e)

    @app_commands.command(name="userinfo", description="معلومات عضو")
    @app_commands.describe(member="العضو (الافتراضي أنت)")
    async def cmd_userinfo(self, i: discord.Interaction, member: discord.Member | None = None):
        m = member or i.user
        e = card(f"👤 {m.display_name}")
        e.set_thumbnail(url=m.display_avatar.url)
        e.add_field(name="الآيدي", value=f"`{m.id}`")
        e.add_field(name="إنشاء الحساب", value=discord.utils.format_dt(m.created_at, "D"))
        if m.joined_at:
            e.add_field(name="دخل السيرفر", value=discord.utils.format_dt(m.joined_at, "D"))
        roles = [r.mention for r in reversed(m.roles[1:])][:10]
        e.add_field(name="الرتب", value=" ".join(roles) or "بدون رتب", inline=False)
        await i.response.send_message(embed=e, allowed_mentions=discord.AllowedMentions.none())

    @app_commands.command(name="serverinfo", description="معلومات السيرفر")
    async def cmd_serverinfo(self, i: discord.Interaction):
        g = i.guild
        e = card(f"🏰 {g.name}")
        if g.icon:
            e.set_thumbnail(url=g.icon.url)
        e.add_field(name="المالك", value=f"<@{g.owner_id}>")
        e.add_field(name="الأعضاء", value=str(g.member_count))
        e.add_field(name="الرومات", value=f"💬 {len(g.text_channels)} • 🔊 {len(g.voice_channels)}")
        e.add_field(name="الرتب", value=str(len(g.roles)))
        e.add_field(name="البوستات", value=str(g.premium_subscription_count))
        e.add_field(name="تاريخ الإنشاء", value=discord.utils.format_dt(g.created_at, "D"))
        await i.response.send_message(embed=e)

    @app_commands.command(name="roll", description="رمي نرد")
    @app_commands.describe(sides="عدد الأوجه (الافتراضي 6)")
    async def cmd_roll(self, i: discord.Interaction, sides: app_commands.Range[int, 2, 1000] = 6):
        await i.response.send_message(f"🎲 طلع لك **{random.randint(1, sides)}** (من {sides})")

    @app_commands.command(name="coin", description="رمي عملة")
    async def cmd_coin(self, i: discord.Interaction):
        await i.response.send_message(f"🪙 طلعت **{random.choice(['صورة', 'كتابة'])}**")

    @app_commands.command(name="poll", description="تصويت سريع")
    @app_commands.describe(question="السؤال", option1="الاختيار 1", option2="الاختيار 2",
                           option3="الاختيار 3 (اختياري)", option4="الاختيار 4 (اختياري)")
    async def cmd_poll(self, i: discord.Interaction, question: str, option1: str, option2: str,
                       option3: str | None = None, option4: str | None = None):
        opts = [o for o in (option1, option2, option3, option4) if o]
        desc = "\n".join(f"{NUMS[k]} {o[:200]}" for k, o in enumerate(opts))
        await i.response.send_message(
            embed=card(f"📊 {question[:250]}", desc),
            allowed_mentions=discord.AllowedMentions.none())
        msg = await i.original_response()
        for k in range(len(opts)):
            try:
                await msg.add_reaction(NUMS[k])
            except discord.HTTPException:
                break


async def setup(bot: commands.Bot):
    cog = Commands(bot)
    await bot.add_cog(cog)
    cog.registry = {c.name: c for c in cog.get_app_commands()}
    bot.tree.clear_commands(guild=None)  # ما فيه أوامر عامة، كل سيرفر بمزامنته


# ====================== صفحات لوحة التحكم ======================
PAGE_CSS = """<style>
.one{width:calc(50% - 6px);margin:12px auto 0}
.pz{background:#2a0508!important;border-color:#a30d26!important;color:#ffb3b3!important}
.cmh{display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:8px}
.cmh .ic{font-size:26px}
.cmh code{background:#0b0607;border:1px solid #c8a45d3d;border-radius:8px;padding:2px 10px;color:#e8cf9a;direction:ltr}
.st{margin-inline-start:auto;font-size:12px;padding:3px 10px;border-radius:20px;border:1px solid #c8a45d55}
.st.on{background:#12351f;border-color:#2c6b45;color:#9be8b3}
.use{direction:ltr;text-align:left;background:#0b0607;border-radius:10px;padding:8px 12px;margin:8px 0;color:#d9c28f;font-family:monospace;font-size:13px;overflow-x:auto}
.xb{background:#140a0d;border:1px solid #c8a45d33;border-radius:14px;padding:12px;margin-top:12px}
.acts{display:flex;gap:8px;margin:12px 0}
.acts .btn{flex:1}
</style>"""

HOME_JS = r"""<script>(function(){
var S=__P__,b=document.getElementById('pz'),n=document.getElementById('pnote');
function draw(){b.textContent=S.paused?'▶️ تشغيل المزامنة':'⏸️ إيقاف مزامنة الأوامر';
b.classList.toggle('pz',!S.paused);n.textContent='';
if(S.paused){var d=document.createElement('div');d.className='card err';d.textContent='⏸️ مزامنة الأوامر موقوفة حالياً، ما أحد يقدر يزامن.';n.appendChild(d)}}
b.onclick=function(){b.disabled=true;
fetch('/commands/api/pause',{method:'POST',credentials:'same-origin',headers:{'X-CSRF':S.csrf,'Content-Type':'application/json'},body:JSON.stringify({paused:!S.paused})})
.then(function(r){return r.json()}).then(function(r){b.disabled=false;if(r.ok){S.paused=r.paused;draw()}else alert(r.error||'صار خطأ')})
.catch(function(){b.disabled=false;alert('تعذر الاتصال')})};
draw()})();</script>"""

EDIT = r"""
<div class="row"><h1>__ICON__ __WORD__</h1><a class="btn alt sm" href="/commands/__CAT__">رجوع</a></div>
<p class="muted">السيرفر: __GNAME__</p>
<div id="pn"></div>
<div class="acts"><button class="btn sm" id="all">🔄 مزامنة الكل</button><button class="btn alt sm" id="none">🗑️ إلغاء مزامنة الكل</button></div>
<div id="list"></div>
<div class="toast" id="toast"></div>
<script>
(function(){
var S=__INIT__;
var BASE='/commands/api/'+S.gid,tt;
function $(i){return document.getElementById(i)}
function el(t,c,x){var n=document.createElement(t);if(c)n.className=c;if(x!==undefined)n.textContent=x;return n}
function toast(t){var b=$('toast');b.textContent=t;b.classList.add('on');clearTimeout(tt);tt=setTimeout(function(){b.classList.remove('on')},2800)}
function post(u,b){return fetch(u,{method:'POST',credentials:'same-origin',headers:{'X-CSRF':S.csrf,'Content-Type':'application/json'},body:JSON.stringify(b)}).then(function(r){return r.json()}).catch(function(){return {ok:false,error:'تعذر الاتصال بالسيرفر.'}})}
function fill(s,list,val,empty){s.textContent='';var o=document.createElement('option');o.value='0';o.textContent=empty;s.appendChild(o);
list.forEach(function(x){var p=document.createElement('option');p.value=x.id;p.textContent=x.name;s.appendChild(p)});
s.value=String(val||'0');if(s.value!==String(val||'0'))s.value='0'}
function sel(list,val,empty,fn){var s=document.createElement('select');fill(s,list,val,empty);s.onchange=function(){fn(this.value)};return s}

if(S.paused){var pb=el('div','card err','⏸️ مزامنة الأوامر موقوفة حالياً من صاحب البوت.');$('pn').appendChild(pb)}

var stEls={},btEls={};
function paint(n){var on=S.cfg.cmds[n].synced;
stEls[n].textContent=on?'✅ مفعّل في ديسكورد':'⚪ غير مزامن';stEls[n].className='st'+(on?' on':'');
btEls[n].textContent=on?'🗑️ إلغاء المزامنة':'🔄 مزامنة'}
function doSync(names,on){
if(S.paused){toast('⏸️ مزامنة الأوامر موقوفة حالياً');return}
toast('⏳ جاري المزامنة...');
post(BASE+'/sync',{names:names,on:on}).then(function(r){
if(!r.ok){toast(r.error||'صار خطأ');return}
Object.keys(r.synced).forEach(function(n){S.cfg.cmds[n].synced=r.synced[n]});
S.items.forEach(function(it){paint(it.name)});
toast(on?'✅ تمت المزامنة':'🗑️ تم إلغاء المزامنة')})}
$('all').onclick=function(){doSync(S.items.map(function(x){return x.name}),true)};
$('none').onclick=function(){doSync(S.items.map(function(x){return x.name}),false)};

S.items.forEach(function(it){
var n=it.name,cfg=S.cfg.cmds[n],c=el('div','card');
var h=el('div','cmh');h.appendChild(el('span','ic',it.icon));h.appendChild(el('code','','/'+n));h.appendChild(el('b','',it.title));
var st=el('span','st');stEls[n]=st;h.appendChild(st);c.appendChild(h);
c.appendChild(el('div','muted',it.info));
c.appendChild(el('div','use',it.usage));
c.appendChild(el('label','','الرتبة اللي تقدر تستخدم الأمر'));
c.appendChild(sel(S.roles,cfg.role,it.dflt,function(v){cfg.role=v}));
c.appendChild(el('div','muted','الأدمن يقدر يستخدمه دايماً.'));

if(n==='jail'){
var x=el('div','xb');x.appendChild(el('b','','⛓️ إعدادات السجن'));
x.appendChild(el('div','muted','رتبة السجن تسحب كل رتب العضو وصلاحياته وتخليه يشوف روم السجن بس، ولما تفكه ترجع له رتبه. اختر الروم ثم اضغط «ضبط السجن تلقائياً» ينشئ الرتبة ويضبط الصلاحيات. أعد الضغط لما تضيف رومات جديدة.'));
x.appendChild(el('label','','روم السجن'));
x.appendChild(sel(S.channels,S.cfg.jail.channel_id,'— اختر الروم —',function(v){S.cfg.jail.channel_id=v}));
x.appendChild(el('label','','رتبة السجن'));
var jr=sel(S.roles,S.cfg.jail.role_id,'— اختر أو اتركها ينشئها البوت —',function(v){S.cfg.jail.role_id=v});x.appendChild(jr);
var au=el('button','btn alt wide','⚙️ ضبط السجن تلقائياً');au.type='button';au.style.marginTop='12px';
au.onclick=function(){au.disabled=true;
post(BASE+'/jailsetup',{channel_id:S.cfg.jail.channel_id,role_id:S.cfg.jail.role_id}).then(function(r){
au.disabled=false;if(!r.ok){toast(r.error||'صار خطأ');return}
if(!S.roles.some(function(q){return q.id===r.role_id}))S.roles.unshift({id:r.role_id,name:r.role_name});
S.cfg.jail.role_id=r.role_id;fill(jr,S.roles,r.role_id,'— اختر أو اتركها ينشئها البوت —');toast(r.message)})};
x.appendChild(au);c.appendChild(x)}

if(n==='lock'){
var y=el('div','xb');y.appendChild(el('b','','🔒 إعدادات القفل'));
y.appendChild(el('label','','الرتبة اللي تقدر تكتب لما ينقفل الروم'));
y.appendChild(sel(S.roles,S.cfg.lock.talk_role,'— بدون (الكل ينمنع ما عدا الأدمن) —',function(v){S.cfg.lock.talk_role=v}));
c.appendChild(y)}

if(n==='unlock')c.appendChild(el('div','muted','يرجّع الكتابة بعد القفل. رتبة الكتابة تحددها من لوحة أمر القفل.'));
if(n==='unjail')c.appendChild(el('div','muted','يستخدم نفس إعدادات السجن من لوحة أمر السجن.'));

var a=el('div','acts');
var sv=el('button','btn alt','💾 حفظ');sv.type='button';
sv.onclick=function(){var p={name:n,role:cfg.role};if(n==='jail')p.jail=S.cfg.jail;if(n==='lock')p.lock=S.cfg.lock;
sv.disabled=true;post(BASE+'/save',p).then(function(r){sv.disabled=false;toast(r.ok?'✅ تم الحفظ':(r.error||'صار خطأ'))})};
var sy=el('button','btn','');sy.type='button';btEls[n]=sy;
sy.onclick=function(){doSync([n],!S.cfg.cmds[n].synced)};
a.appendChild(sv);a.appendChild(sy);c.appendChild(a);
$('list').appendChild(c);paint(n)});
})();
</script>
"""


def register_web(app, cog: Commands):
    import dashboard as D
    from fastapi import Request
    from fastapi.responses import JSONResponse, RedirectResponse
    from urllib.parse import urlencode

    bot, e, jerr = cog.bot, D.e, D.jerr

    async def is_owner(sess) -> bool:
        try:
            return await bot.is_owner(discord.Object(id=sess["uid"]))
        except Exception:
            return False

    def rows(sess: dict, prefix: str) -> str:
        out = ""
        for gid, g in sess["guilds"].items():
            if g["icon"]:
                img = f'<img class="gi" src="https://cdn.discordapp.com/icons/{gid}/{e(g["icon"])}.png?size=64" alt="">'
            else:
                img = f'<div class="gi ph">{e(g["name"][:1])}</div>'
            if bot.get_guild(int(gid)):
                act = f'<a class="btn sm" href="{prefix}/{gid}">تعديل</a>'
            else:
                q = urlencode({"client_id": D.CLIENT_ID, "scope": "bot applications.commands",
                               "permissions": D.BOT_PERMS | 2 | 4 | (1 << 40), "guild_id": gid,
                               "disable_guild_select": "true"})
                act = f'<a class="btn sm alt" href="https://discord.com/oauth2/authorize?{q}">إضافة البوت</a>'
            out += f'<div class="card row g">{img}<b class="gn">{e(g["name"])}</b>{act}</div>'
        return out or '<div class="card muted">ما لقيت سيرفرات تملك فيها صلاحية Manage Server.</div>'

    def jguard(request: Request, gid: int):
        sess = D.get_session(request)
        if not sess:
            return None, None, jerr("انتهت الجلسة، سجّل دخول من جديد.", 401)
        guild = bot.get_guild(gid)
        if str(gid) not in sess["guilds"] or guild is None:
            return None, None, jerr("ما عندك صلاحية على هذا السيرفر.", 403)
        if not D.csrf_ok(sess, request.headers.get("x-csrf", "")):
            return None, None, jerr("انتهت الجلسة، حدّث الصفحة.", 403)
        return sess, guild, None

    # ---------- الصفحة الرئيسية ----------
    @app.get("/commands")
    async def c_home(request: Request):
        sess = D.get_session(request)
        if not sess:
            return RedirectResponse("/")
        owner = await is_owner(sess)
        paused = await cog.get_paused()

        def box(cat):
            c = CATALOG[cat]
            return (f'<div class="card wc"><div class="ic">{c["icon"]}</div><h3>{e(c["word"])}</h3>'
                    f'<p>{e(c["about"])}</p><a class="btn sm" href="/commands/{cat}">تعديل</a></div>')

        btn = '<button type="button" class="btn alt sm" id="pz"></button>' if owner else ""
        note = ('<div class="card err">⏸️ مزامنة الأوامر موقوفة حالياً.</div>' if paused and not owner else "")
        body = (PAGE_CSS + f'<div class="row"><h1>⌨️ الأوامر</h1>{btn}</div>'
                f'<div id="pnote">{note}</div><p class="muted">اختر القسم اللي تبي تعدّله</p>'
                f'<div class="duo">{box("admin")}{box("normal")}</div>'
                f'<div class="one">{box("sub")}</div>')
        if owner:
            body += HOME_JS.replace("__P__", D.json_for_script({"paused": paused, "csrf": sess["csrf"]}))
        return D.app_page(sess, "الأوامر", body)

    @app.get("/commands/{cat}")
    async def c_servers(request: Request, cat: str):
        sess = D.get_session(request)
        if not sess:
            return RedirectResponse("/")
        if cat not in CATALOG:
            return RedirectResponse("/commands")
        c = CATALOG[cat]
        body = (f'<div class="row"><h1>{c["icon"]} {e(c["word"])}</h1>'
                f'<a class="btn alt sm" href="/commands">رجوع</a></div>'
                f'<p class="muted">اختر السيرفر اللي تبي تعدّل أوامره</p>' + rows(sess, f"/commands/{cat}"))
        return D.app_page(sess, c["word"], body)

    @app.get("/commands/{cat}/{gid}")
    async def c_edit(request: Request, cat: str, gid: int):
        sess = D.get_session(request)
        if not sess:
            return RedirectResponse("/")
        if cat not in CATALOG:
            return RedirectResponse("/commands")
        guild = bot.get_guild(gid)
        if str(gid) not in sess["guilds"] or guild is None:
            return D.app_page(sess, "ممنوع", '<div class="card err">ما عندك صلاحية على هذا السيرفر.</div>'
                                              f'<a class="btn" href="/commands/{cat}">رجوع</a>', 403)
        cfg = await cog.load(gid)
        c = CATALOG[cat]
        init = {
            "gid": str(gid), "csrf": sess["csrf"], "paused": await cog.get_paused(),
            "items": [{"name": n, "icon": ic, "title": t, "usage": u, "info": inf,
                       "dflt": ("الجميع" if not p else f"الافتراضي: صلاحية {PERM_AR[p]}")}
                      for n, ic, t, p, u, inf in c["items"]],
            "cfg": strify(cfg),
            "roles": [{"id": str(r.id), "name": r.name}
                      for r in reversed(guild.roles) if not r.is_default() and not r.managed][:100],
            "channels": [{"id": str(ch.id), "name": f"# {ch.name}"} for ch in guild.text_channels][:100],
        }
        body = (PAGE_CSS + EDIT.replace("__ICON__", c["icon"]).replace("__WORD__", e(c["word"]))
                .replace("__CAT__", cat).replace("__GNAME__", e(guild.name))
                .replace("__INIT__", D.json_for_script(init)))
        return D.app_page(sess, c["word"], body)

    # ---------- واجهات JSON ----------
    @app.post("/commands/api/pause")
    async def c_pause(request: Request):
        sess = D.get_session(request)
        if not sess:
            return jerr("انتهت الجلسة.", 401)
        if not D.csrf_ok(sess, request.headers.get("x-csrf", "")):
            return jerr("انتهت الجلسة، حدّث الصفحة.", 403)
        if not await is_owner(sess):
            return jerr("هذا الزر لصاحب البوت فقط.", 403)
        d = await D.read_json(request) or {}
        paused = bool(d.get("paused"))
        await cog.set_paused(paused)
        return JSONResponse({"ok": True, "paused": paused})

    @app.post("/commands/api/{gid}/save")
    async def c_save(request: Request, gid: int):
        sess, guild, deny = jguard(request, gid)
        if deny:
            return deny
        d = await D.read_json(request)
        name = str((d or {}).get("name", ""))
        if d is None or name not in ITEMS:
            return jerr("بيانات غير صحيحة.")
        cfg = await cog.load(gid)
        roles = {r.id for r in guild.roles if not r.is_default()}
        chans = {c.id for c in guild.text_channels}
        rid = _i(d.get("role"))
        cfg["cmds"][name]["role"] = rid if rid in roles else 0
        if name == "jail" and isinstance(d.get("jail"), dict):
            ch, rl = _i(d["jail"].get("channel_id")), _i(d["jail"].get("role_id"))
            cfg["jail"] = {"channel_id": ch if ch in chans else 0, "role_id": rl if rl in roles else 0}
        if name == "lock" and isinstance(d.get("lock"), dict):
            tr = _i(d["lock"].get("talk_role"))
            cfg["lock"] = {"talk_role": tr if tr in roles else 0}
        await cog.save(gid, cfg)
        return JSONResponse({"ok": True})

    @app.post("/commands/api/{gid}/sync")
    async def c_sync(request: Request, gid: int):
        sess, guild, deny = jguard(request, gid)
        if deny:
            return deny
        if await cog.get_paused():
            return jerr("مزامنة الأوامر موقوفة حالياً.")
        d = await D.read_json(request)
        if d is None or not isinstance(d.get("names"), list):
            return jerr("بيانات غير صحيحة.")
        names = [n for n in d["names"] if n in ITEMS]
        if not names:
            return jerr("ما فيه أوامر للمزامنة.")
        on = bool(d.get("on"))
        cfg = await cog.load(gid)
        for n in names:
            cfg["cmds"][n]["synced"] = on
        err = await cog.sync_guild(guild, cfg)
        if err:
            return jerr(err)
        await cog.save(gid, cfg)
        return JSONResponse({"ok": True, "synced": {n: c["synced"] for n, c in cfg["cmds"].items()}})

    @app.post("/commands/api/{gid}/jailsetup")
    async def c_jail(request: Request, gid: int):
        sess, guild, deny = jguard(request, gid)
        if deny:
            return deny
        d = await D.read_json(request) or {}
        ch = guild.get_channel(_i(d.get("channel_id")))
        if not isinstance(ch, discord.TextChannel):
            return jerr("اختر روم السجن أول.")
        me = guild.me
        if not (me.guild_permissions.manage_roles and me.guild_permissions.manage_channels):
            return jerr("البوت يحتاج صلاحية إدارة الرتب وإدارة الرومات.")
        role = guild.get_role(_i(d.get("role_id")))
        if role is None:
            try:
                role = await guild.create_role(name="⛓️ مسجون", permissions=discord.Permissions.none(),
                                               reason="رتبة السجن")
            except discord.HTTPException:
                return jerr("ما قدرت أنشئ رتبة السجن.")
        elif role.is_default() or role.managed or role >= me.top_role:
            return jerr("ما أقدر أتحكم بهذي الرتبة (رتبتها أعلى من البوت أو خاصة).")
        cfg = await cog.load(gid)
        cfg["jail"] = {"channel_id": ch.id, "role_id": role.id}
        await cog.save(gid, cfg)
        cog.spawn(cog.apply_jail_perms(guild, role, ch))
        return JSONResponse({"ok": True, "role_id": str(role.id), "role_name": role.name,
                             "message": "✅ تم الحفظ، وجاري ضبط صلاحيات السجن في الخلفية (قد ياخذ دقيقة)"})
