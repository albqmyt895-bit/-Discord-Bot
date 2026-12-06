import logging
import os
import re

import discord
from discord.ext import commands

log = logging.getLogger("bot")
BASE_URL = (os.getenv("BASE_URL") or "").rstrip("/")
VAR = re.compile(r"\{(user|name|server|number|count)\}")
AR_DIGITS = str.maketrans("0123456789", "٠١٢٣٤٥٦٧٨٩")


def abs_url(img: str) -> str | None:
    if not img:
        return None
    return BASE_URL + img if img.startswith("/") else img


def hex_color(s: str) -> int:
    try:
        return int(s.lstrip("#"), 16)
    except ValueError:
        return 0xB3121B


def fmt_number(n: int, fmt: str) -> str:
    s = str(n)
    if fmt == "hash":
        return "#" + s
    if fmt == "arabic":
        return s.translate(AR_DIGITS)
    return s


def clean(t: str) -> str:
    return discord.utils.escape_markdown(discord.utils.escape_mentions(t))


class Welcome(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    # ---------- بناء الرسالة ----------
    def render(self, text: str, kind: str, member, guild, number: int, fmt: str) -> str:
        name = clean(member.display_name)
        vals = {
            "user": member.mention if kind == "welcome" else f"**{name}**",
            "name": name,
            "server": clean(guild.name),
            "number": fmt_number(number, fmt),
            "count": str(guild.member_count or 0),
        }
        return VAR.sub(lambda m: vals[m.group(1)], text)

    def build(self, kind: str, member, guild, s: dict, number: int):
        fmt = s["numbering"]["format"]

        def r(t: str) -> str:
            return self.render(t, kind, member, guild, number, fmt)

        p = s["panel"]
        content = r(s["message"]).strip()[:2000] or None
        desc = r(p["description"])
        if s["numbering"]["on"] and s["numbering"]["text"].strip():
            line = r(s["numbering"]["text"])
            desc = f"{desc}\n\n{line}" if desc.strip() else line

        embed = discord.Embed(
            title=r(p["title"])[:256] or None,
            description=desc[:4096] or None,
            color=hex_color(p["color"]))
        if p["thumbnail"]:
            embed.set_thumbnail(url=member.display_avatar.url)
        if s["image"]:
            embed.set_image(url=abs_url(s["image"]))
        footer = r(p["footer"])[:2048]
        if footer:
            embed.set_footer(text=footer)
        if p["timestamp"]:
            embed.timestamp = discord.utils.utcnow()
        return content, embed

    @staticmethod
    def check_channel(channel: discord.TextChannel) -> str | None:
        p = channel.permissions_for(channel.guild.me)
        if not (p.view_channel and p.send_messages and p.embed_links):
            return "البوت ما عنده صلاحية الإرسال أو الـ Embed في هذا الروم."
        return None

    # ---------- إرسال (تستدعيها الصفحة للتجربة، والأحداث) ----------
    async def post(self, channel: discord.TextChannel, member, kind: str,
                   s: dict, number: int) -> str | None:
        if err := self.check_channel(channel):
            return err
        content, embed = self.build(kind, member, channel.guild, s, number)
        mentions = discord.AllowedMentions(
            everyone=False, roles=False,
            users=[member] if kind == "welcome" else False)
        try:
            await channel.send(content=content, embed=embed, allowed_mentions=mentions)
        except discord.HTTPException:
            return "فشل الإرسال، تأكد من الصورة وصلاحيات البوت."
        return None

    async def fire(self, guild: discord.Guild, member, kind: str, number: int):
        s = await self.bot.db.get_wl_settings(guild.id, kind)
        if not s["enabled"] or not s["channel_id"]:
            return
        channel = guild.get_channel(s["channel_id"])
        if not isinstance(channel, discord.TextChannel):
            return
        err = await self.post(channel, member, kind, s, number)
        if err:
            log.warning("فشل %s في %s: %s", kind, guild.id, err)

    # ---------- الأحداث ----------
    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member):
        if member.bot:
            return
        guild = member.guild
        number = guild.member_count or 1
        await self.bot.db.set_member_number(guild.id, member.id, number)
        await self.fire(guild, member, "welcome", number)

    @commands.Cog.listener()
    async def on_member_remove(self, member: discord.Member):
        if member.bot:
            return
        guild = member.guild
        number = await self.bot.db.get_member_number(guild.id, member.id)
        if number is None:
            number = (guild.member_count or 0) + 1
        await self.fire(guild, member, "leave", number)


async def setup(bot: commands.Bot):
    await bot.add_cog(Welcome(bot))
