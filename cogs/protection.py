import logging
import re
import time
from collections import defaultdict, deque
from datetime import timedelta

import discord
from discord.ext import commands

import modules as M

log = logging.getLogger("bot")
URL = re.compile(r"(https?://|www\.)\S+", re.I)
INVITE = re.compile(r"(discord\.gg|discord(app)?\.com/invite|discord\.me)/\S+", re.I)
NOMENT = discord.AllowedMentions.none()


class Protection(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.msgs = defaultdict(deque)
        self.strikes = defaultdict(list)
        self.joins = defaultdict(deque)

    @staticmethod
    def exempt(member: discord.Member, s: dict) -> bool:
        return (member.guild_permissions.administrator
                or any(r.id in s["exempt_roles"] for r in member.roles))

    def detect(self, m: discord.Message, s: dict, spam: bool = True) -> str | None:
        text = m.content or ""
        if s["mass_on"] and len(set(m.mentions)) + len(set(m.role_mentions)) >= s["mass_limit"]:
            return "منشن جماعي"
        if s["links_on"] and URL.search(text):
            return "إرسال روابط"
        if s["invites_on"] and INVITE.search(text):
            return "روابط دعوات"
        if s["words_on"]:
            low = text.lower()
            for w in s["words"].splitlines():
                w = w.strip().lower()
                if w and w in low:
                    return "كلمة ممنوعة"
        if spam and s["spam_on"]:
            now = time.monotonic()
            q = self.msgs[(m.guild.id, m.author.id)]
            q.append(now)
            while q and now - q[0] > s["spam_secs"]:
                q.popleft()
            if len(q) >= s["spam_msgs"]:
                q.clear()
                return "سبام"
        return None

    async def check(self, m: discord.Message, spam: bool):
        if m.author.bot or m.guild is None or not isinstance(m.author, discord.Member):
            return
        s = await M.get(self.bot.db, m.guild.id, "protection")
        if not s["enabled"] or self.exempt(m.author, s):
            return
        reason = self.detect(m, s, spam)
        if reason:
            await self.violate(m, s, reason)

    @commands.Cog.listener()
    async def on_message(self, m: discord.Message):
        await self.check(m, True)

    @commands.Cog.listener()
    async def on_message_edit(self, before: discord.Message, after: discord.Message):
        if before.content != after.content:
            await self.check(after, False)

    async def violate(self, m: discord.Message, s: dict, reason: str):
        g = m.guild
        try:
            await m.delete()
        except discord.HTTPException:
            pass
        try:
            await m.channel.send(f"⚠️ {m.author.mention} ممنوع: **{reason}**", delete_after=6,
                                 allowed_mentions=discord.AllowedMentions(users=[m.author]))
        except discord.HTTPException:
            pass
        now = time.monotonic()
        key = (g.id, m.author.id)
        st = [t for t in self.strikes[key] if now - t < 600] + [now]
        result = None
        if len(st) >= s["strikes"] and s["punish"] != "none":
            st = []
            result = await self.punish(m.author, s["punish"], s["punish_minutes"], reason)
        self.strikes[key] = st
        await self.log(g, s, m.author, reason, m.channel.mention, result, m.content)

    async def punish(self, member: discord.Member, kind: str, minutes: int, reason: str) -> str:
        g = member.guild
        if member.id == g.owner_id or member.top_role >= g.me.top_role:
            return "تعذر (رتبته أعلى من البوت)"
        try:
            if kind == "timeout":
                await member.timeout(timedelta(minutes=minutes), reason=f"الحماية: {reason}")
                return f"كتم {minutes} دقيقة"
            if kind == "kick":
                await member.kick(reason=f"الحماية: {reason}")
                return "طرد"
            if kind == "ban":
                await member.ban(reason=f"الحماية: {reason}")
                return "حظر"
        except discord.HTTPException:
            return "تعذر (صلاحيات البوت)"
        return "-"

    async def log(self, guild, s, user, reason, where, result, content):
        ch = guild.get_channel(s["log_channel"]) if s["log_channel"] else None
        if not isinstance(ch, discord.TextChannel):
            return
        e = discord.Embed(title="🛡️ مخالفة", color=0xA30D26, timestamp=discord.utils.utcnow())
        if user:
            e.add_field(name="العضو", value=f"{user.mention} (`{user.id}`)")
        e.add_field(name="السبب", value=reason)
        e.add_field(name="المكان", value=where or "-")
        if result:
            e.add_field(name="الإجراء", value=result)
        if content:
            e.add_field(name="الرسالة", value=content[:1000], inline=False)
        try:
            await ch.send(embed=e, allowed_mentions=NOMENT)
        except discord.HTTPException:
            pass

    # ---------- الدخول: حسابات جديدة + ريد ----------
    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member):
        if member.bot:
            return
        g = member.guild
        s = await M.get(self.bot.db, g.id, "protection")
        if not s["enabled"]:
            return
        if s["newacc_on"]:
            age = (discord.utils.utcnow() - member.created_at).days
            if age < s["newacc_days"]:
                res = await self.punish(member, s["newacc_action"], 60, "حساب جديد")
                await self.log(g, s, member, f"حساب جديد ({age} يوم)", "دخول السيرفر", res, "")
                return
        if s["raid_on"]:
            now = time.monotonic()
            q = self.joins[g.id]
            q.append((now, member))
            while q and now - q[0][0] > s["raid_secs"]:
                q.popleft()
            if len(q) >= s["raid_joins"]:
                batch = [mm for _, mm in q]
                q.clear()
                done = 0
                for mm in batch:
                    res = await self.punish(mm, s["raid_action"], 60, "ريد")
                    if res and not res.startswith("تعذر"):
                        done += 1
                await self.log(g, s, None, f"🚨 هجوم ريد ({len(batch)} عضو)", "دخول السيرفر",
                               f"تم تنفيذ الإجراء على {done}", "")


async def setup(bot: commands.Bot):
    await bot.add_cog(Protection(bot))
