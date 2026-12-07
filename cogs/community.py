import logging
import os
import re

import discord
from discord.ext import commands

import modules as M

log = logging.getLogger("bot")
BASE_URL = (os.getenv("BASE_URL") or "").rstrip("/")
VAR = re.compile(r"\{(user|name|server|number|count)\}")
NOMENT = discord.AllowedMentions.none()


def abs_url(u: str) -> str | None:
    if not u:
        return None
    return BASE_URL + u if u.startswith("/") else u


def hexc(s: str) -> int:
    try:
        return int(s.lstrip("#"), 16)
    except ValueError:
        return 0xB3121B


def clean(t: str) -> str:
    return discord.utils.escape_markdown(discord.utils.escape_mentions(t))


class Community(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    # ================= الترحيب والمغادرة =================
    def build(self, kind, member, guild, s, number):
        name = clean(member.display_name)
        vals = {"user": member.mention if kind == "welcome" else f"**{name}**",
                "name": name, "server": clean(guild.name),
                "number": str(number), "count": str(guild.member_count or 0)}

        def r(t):
            return VAR.sub(lambda m: vals[m.group(1)], t)

        desc = r(s["description"])
        if s["numbering"] and s["num_text"].strip():
            line = r(s["num_text"])
            desc = f"{desc}\n\n{line}" if desc.strip() else line
        e = discord.Embed(title=r(s["title"])[:256] or None, description=desc[:4096] or None,
                          color=hexc(s["color"]), timestamp=discord.utils.utcnow())
        if s["thumb"]:
            e.set_thumbnail(url=member.display_avatar.url)
        if s["image"]:
            e.set_image(url=abs_url(s["image"]))
        foot = r(s["footer"])[:2048]
        if foot:
            e.set_footer(text=foot)
        return r(s["message"]).strip()[:2000] or None, e

    async def post(self, channel, member, kind, s, number) -> str | None:
        p = channel.permissions_for(channel.guild.me)
        if not (p.view_channel and p.send_messages and p.embed_links):
            return "البوت ما عنده صلاحية الإرسال أو الـ Embed في هذا الروم."
        content, embed = self.build(kind, member, channel.guild, s, number)
        mentions = discord.AllowedMentions(everyone=False, roles=False,
                                           users=[member] if kind == "welcome" else False)
        try:
            await channel.send(content=content, embed=embed, allowed_mentions=mentions)
        except discord.HTTPException:
            return "فشل الإرسال، تأكد من الصورة وصلاحيات البوت."
        return None

    async def test(self, guild, kind, member) -> str | None:
        s = await M.get(self.bot.db, guild.id, kind)
        ch = guild.get_channel(s["channel"]) if s["channel"] else None
        if not isinstance(ch, discord.TextChannel):
            return "اختر الروم واحفظ أول."
        return await self.post(ch, member, kind, s, guild.member_count or 1)

    # ================= الدخول =================
    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member):
        g, db = member.guild, self.bot.db
        ar = await M.get(db, g.id, "autoroles")
        if ar["enabled"]:
            ids = ar["bot_roles"] if member.bot else ar["member_roles"]
            roles = [g.get_role(i) for i in ids]
            roles = [r for r in roles if r and not r.managed and r < g.me.top_role]
            if roles:
                try:
                    await member.add_roles(*roles, reason="رتب تلقائية")
                except discord.HTTPException:
                    pass
        if member.bot:
            return
        number = g.member_count or 1
        await db.set_member_number(g.id, member.id, number)
        s = await M.get(db, g.id, "welcome")
        if s["enabled"] and s["channel"]:
            ch = g.get_channel(s["channel"])
            if isinstance(ch, discord.TextChannel):
                err = await self.post(ch, member, "welcome", s, number)
                if err:
                    log.warning("فشل الترحيب في %s: %s", g.id, err)
        await self.log(g, "member_join", discord.Embed(
            title="📥 دخل عضو", description=f"{member.mention} (`{member.id}`)",
            color=0x2ECC71, timestamp=discord.utils.utcnow()))

    @commands.Cog.listener()
    async def on_member_remove(self, member: discord.Member):
        if member.bot:
            return
        g, db = member.guild, self.bot.db
        number = await db.get_member_number(g.id, member.id) or (g.member_count or 0) + 1
        s = await M.get(db, g.id, "leave")
        if s["enabled"] and s["channel"]:
            ch = g.get_channel(s["channel"])
            if isinstance(ch, discord.TextChannel):
                await self.post(ch, member, "leave", s, number)
        await self.log(g, "member_leave", discord.Embed(
            title="📤 طلع عضو", description=f"{member} (`{member.id}`)",
            color=0xE74C3C, timestamp=discord.utils.utcnow()))

    # ================= اللوق =================
    async def log(self, guild: discord.Guild, key: str, embed: discord.Embed):
        s = await M.get(self.bot.db, guild.id, "logs")
        if not s["enabled"] or not s[key]:
            return
        ch = guild.get_channel(s["channel"]) if s["channel"] else None
        if isinstance(ch, discord.TextChannel):
            try:
                await ch.send(embed=embed, allowed_mentions=NOMENT)
            except discord.HTTPException:
                pass

    @commands.Cog.listener()
    async def on_message_delete(self, m: discord.Message):
        if m.guild is None or m.author.bot:
            return
        e = discord.Embed(title="🗑️ رسالة محذوفة", color=0xE74C3C, timestamp=discord.utils.utcnow(),
                          description=(m.content or "(بدون نص)")[:1500])
        e.add_field(name="الكاتب", value=f"{m.author.mention}")
        e.add_field(name="الروم", value=m.channel.mention)
        await self.log(m.guild, "msg_delete", e)

    @commands.Cog.listener()
    async def on_message_edit(self, b: discord.Message, a: discord.Message):
        if a.guild is None or a.author.bot or b.content == a.content:
            return
        e = discord.Embed(title="✏️ رسالة معدلة", color=0xF1C40F, timestamp=discord.utils.utcnow(),
                          url=a.jump_url)
        e.add_field(name="قبل", value=(b.content or "-")[:1000], inline=False)
        e.add_field(name="بعد", value=(a.content or "-")[:1000], inline=False)
        e.add_field(name="الكاتب", value=a.author.mention)
        e.add_field(name="الروم", value=a.channel.mention)
        await self.log(a.guild, "msg_edit", e)

    @commands.Cog.listener()
    async def on_member_ban(self, guild, user):
        await self.log(guild, "bans", discord.Embed(
            title="🔨 تم حظر عضو", description=f"{user} (`{user.id}`)",
            color=0xE74C3C, timestamp=discord.utils.utcnow()))

    @commands.Cog.listener()
    async def on_member_unban(self, guild, user):
        await self.log(guild, "bans", discord.Embed(
            title="✅ فك حظر", description=f"{user} (`{user.id}`)",
            color=0x2ECC71, timestamp=discord.utils.utcnow()))

    @commands.Cog.listener()
    async def on_member_update(self, b: discord.Member, a: discord.Member):
        if b.roles == a.roles:
            return
        add = [r.mention for r in a.roles if r not in b.roles]
        rem = [r.mention for r in b.roles if r not in a.roles]
        e = discord.Embed(title="🎭 تغيير رتب", description=a.mention,
                          color=0x3498DB, timestamp=discord.utils.utcnow())
        if add:
            e.add_field(name="أُضيفت", value=" ".join(add))
        if rem:
            e.add_field(name="أُزيلت", value=" ".join(rem))
        await self.log(a.guild, "roles", e)

    @commands.Cog.listener()
    async def on_voice_state_update(self, m: discord.Member, b, a):
        if b.channel == a.channel:
            return
        if b.channel is None:
            t = f"🔊 دخل {a.channel.mention}"
        elif a.channel is None:
            t = f"🔇 طلع من {b.channel.mention}"
        else:
            t = f"🔁 انتقل من {b.channel.mention} إلى {a.channel.mention}"
        await self.log(m.guild, "voice", discord.Embed(
            description=f"{m.mention} {t}", color=0x9B59B6, timestamp=discord.utils.utcnow()))

    @commands.Cog.listener()
    async def on_guild_channel_create(self, ch):
        await self.log(ch.guild, "channels", discord.Embed(
            title="➕ روم جديد", description=f"{ch.mention} (`{ch.name}`)",
            color=0x2ECC71, timestamp=discord.utils.utcnow()))

    @commands.Cog.listener()
    async def on_guild_channel_delete(self, ch):
        await self.log(ch.guild, "channels", discord.Embed(
            title="➖ روم انحذف", description=f"`{ch.name}`",
            color=0xE74C3C, timestamp=discord.utils.utcnow()))


async def setup(bot: commands.Bot):
    await bot.add_cog(Community(bot))
