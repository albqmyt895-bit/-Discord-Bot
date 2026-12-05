import asyncio
import logging
import os

import discord
from discord.ext import commands

log = logging.getLogger("bot")
BASE_URL = (os.getenv("BASE_URL") or "").rstrip("/")

STYLES = {
    "primary": discord.ButtonStyle.primary,
    "secondary": discord.ButtonStyle.secondary,
    "success": discord.ButtonStyle.success,
    "danger": discord.ButtonStyle.danger,
}


def abs_url(img: str) -> str | None:
    if not img:
        return None
    return BASE_URL + img if img.startswith("/") else img


def hex_color(s: str) -> int:
    try:
        return int(s.lstrip("#"), 16)
    except ValueError:
        return 0xB3121B


class TicketButton(discord.ui.DynamicItem[discord.ui.Button],
                   template=r"tk:(?P<kind>open|close|claim):(?P<i>[0-9]+)"):
    def __init__(self, kind: str, i: int, label, emoji, style):
        super().__init__(discord.ui.Button(
            label=label or None, emoji=emoji or None, style=style,
            custom_id=f"tk:{kind}:{i}"))
        self.kind, self.i = kind, i

    @classmethod
    async def from_custom_id(cls, interaction: discord.Interaction,
                             item: discord.ui.Button, match, /):
        return cls(match["kind"], int(match["i"]), item.label, item.emoji, item.style)

    async def callback(self, interaction: discord.Interaction):
        cog = interaction.client.get_cog("Tickets")
        if cog is None or interaction.guild is None:
            return await interaction.response.send_message(
                "⚠️ النظام غير متاح حالياً.", ephemeral=True)
        if self.kind == "open":
            await cog.handle_open(interaction)
        elif self.kind == "close":
            await cog.handle_close(interaction)
        else:
            await cog.handle_claim(interaction)


class SurveyModal(discord.ui.Modal):
    def __init__(self, cog: "Tickets", questions: list[str]):
        super().__init__(title="قبل لا نفتح التذكرة")
        self.cog = cog
        self.inputs: list[discord.ui.TextInput] = []
        for q in questions[:5]:
            ti = discord.ui.TextInput(label=q[:45], style=discord.TextStyle.paragraph,
                                      max_length=500)
            self.add_item(ti)
            self.inputs.append(ti)

    async def on_submit(self, interaction: discord.Interaction):
        await self.cog.create_ticket(
            interaction, [(t.label, t.value) for t in self.inputs])


class Tickets(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    async def cog_load(self):
        self.bot.add_dynamic_items(TicketButton)

    async def cog_unload(self):
        self.bot.remove_dynamic_items(TicketButton)

    # ---------- إرسال اللوحة (تستدعيها الصفحة) ----------
    async def send_panel(self, channel: discord.TextChannel, s: dict) -> str | None:
        perms = channel.permissions_for(channel.guild.me)
        if not (perms.view_channel and perms.send_messages and perms.embed_links):
            return "البوت ما عنده صلاحية الإرسال أو الـ Embed في هذا الروم."
        embed = discord.Embed(title=s["title"], description=s["description"],
                              color=hex_color(s["color"]))
        if s["image"]:
            embed.set_image(url=abs_url(s["image"]))
        view = discord.ui.View(timeout=None)
        for i, b in enumerate(s["panel_buttons"][:5]):
            view.add_item(TicketButton("open", i, b["label"], b["emoji"],
                                       STYLES.get(b["style"], discord.ButtonStyle.primary)))
        try:
            await channel.send(embed=embed, view=view)
        except discord.HTTPException:
            return "فشل الإرسال، تأكد من الإيموجي والصورة وصلاحيات البوت."
        return None

    async def send_log(self, guild: discord.Guild, s: dict, title: str, desc: str, color: int):
        ch = guild.get_channel(s["log_channel_id"]) if s["log_channel_id"] else None
        if ch:
            try:
                await ch.send(embed=discord.Embed(title=title, description=desc, color=color))
            except discord.HTTPException:
                pass

    # ---------- فتح تذكرة ----------
    async def handle_open(self, interaction: discord.Interaction):
        guild, user = interaction.guild, interaction.user
        s = await self.bot.db.get_ticket_settings(guild.id)

        open_now = 0
        for t in await self.bot.db.get_open_tickets(guild.id, user.id):
            if guild.get_channel(t["channel_id"]) is None:
                await self.bot.db.close_ticket(t["channel_id"])  # روم انحذف يدوياً
            else:
                open_now += 1
        if open_now >= s["max_open"]:
            return await interaction.response.send_message(
                f"❌ عندك {open_now} تذكرة مفتوحة، سكّرها أول.", ephemeral=True)

        if s["survey"]:
            return await interaction.response.send_modal(SurveyModal(self, s["survey"]))
        await interaction.response.defer(ephemeral=True)
        await self.create_ticket(interaction, [])

    async def create_ticket(self, interaction: discord.Interaction, answers: list):
        guild, user = interaction.guild, interaction.user
        if not interaction.response.is_done():
            await interaction.response.defer(ephemeral=True)
        s = await self.bot.db.get_ticket_settings(guild.id)

        base = discord.PermissionOverwrite(
            view_channel=True, send_messages=True, read_message_history=True,
            attach_files=True, embed_links=True)
        overwrites = {
            guild.default_role: discord.PermissionOverwrite(view_channel=False),
            user: base,
            guild.me: discord.PermissionOverwrite(
                view_channel=True, send_messages=True, read_message_history=True,
                embed_links=True, manage_channels=True),
        }
        roles = []
        for rid in s["support_roles"]:
            role = guild.get_role(rid)
            if role:
                roles.append(role)
                overwrites[role] = discord.PermissionOverwrite(
                    view_channel=True, send_messages=True, read_message_history=True,
                    attach_files=True, embed_links=True, manage_messages=True)

        category = guild.get_channel(s["category_id"]) if s["category_id"] else None
        if not isinstance(category, discord.CategoryChannel):
            category = None

        try:
            channel = await guild.create_text_channel(
                name=f"ticket-{user.name}"[:90], category=category,
                overwrites=overwrites, topic=f"ticket:{user.id}",
                reason=f"تذكرة {user}")
        except discord.HTTPException:
            return await interaction.followup.send(
                "⚠️ ما قدرت أنشئ التذكرة، تأكد إن البوت عنده Manage Channels.",
                ephemeral=True)

        await self.bot.db.create_ticket(guild.id, channel.id, user.id)

        embed = discord.Embed(
            title=f"🎫 {s['title']}",
            description=s["welcome"].replace("{user}", user.mention)[:2000],
            color=hex_color(s["color"]))
        for q, a in answers:
            embed.add_field(name=q, value=(a or "-")[:1024], inline=False)

        view = discord.ui.View(timeout=None)
        for i, b in enumerate(s["inside_buttons"][:5]):
            view.add_item(TicketButton(b["type"], i, b["label"], b["emoji"],
                                       STYLES.get(b["style"], discord.ButtonStyle.secondary)))
        mentions = " ".join(r.mention for r in roles)
        await channel.send(content=f"{user.mention} {mentions}".strip(),
                           embed=embed, view=view)
        await interaction.followup.send(f"✅ تم فتح تذكرتك: {channel.mention}", ephemeral=True)
        await self.send_log(guild, s, "🟢 تذكرة جديدة",
                            f"{user.mention} فتح {channel.mention}", 0x2ECC71)

    # ---------- أزرار داخل التذكرة ----------
    def is_support(self, member: discord.Member, s: dict) -> bool:
        return (member.guild_permissions.manage_channels
                or any(r.id in s["support_roles"] for r in member.roles))

    async def handle_close(self, interaction: discord.Interaction):
        t = await self.bot.db.get_ticket(interaction.channel_id)
        if not t or t["status"] != "open":
            return await interaction.response.send_message(
                "❌ هذي مو تذكرة مفتوحة.", ephemeral=True)
        s = await self.bot.db.get_ticket_settings(interaction.guild_id)
        if interaction.user.id != t["user_id"] and not self.is_support(interaction.user, s):
            return await interaction.response.send_message(
                "❌ ما عندك صلاحية تقفل هذي التذكرة.", ephemeral=True)

        await interaction.response.send_message("🔒 بيتم إغلاق التذكرة بعد 5 ثواني...")
        await self.bot.db.close_ticket(interaction.channel_id)
        await self.send_log(interaction.guild, s, "🔴 تم إغلاق تذكرة",
                            f"{interaction.user.mention} أغلق `#{interaction.channel.name}`",
                            0xE74C3C)
        await asyncio.sleep(5)
        try:
            await interaction.channel.delete(reason=f"أغلقها {interaction.user}")
        except discord.HTTPException:
            pass

    async def handle_claim(self, interaction: discord.Interaction):
        t = await self.bot.db.get_ticket(interaction.channel_id)
        if not t or t["status"] != "open":
            return await interaction.response.send_message(
                "❌ هذي مو تذكرة مفتوحة.", ephemeral=True)
        s = await self.bot.db.get_ticket_settings(interaction.guild_id)
        if not self.is_support(interaction.user, s):
            return await interaction.response.send_message(
                "❌ الاستلام لفريق الدعم فقط.", ephemeral=True)
        if t["claimed_by"]:
            return await interaction.response.send_message(
                f"⚠️ التذكرة مستلمة من <@{t['claimed_by']}>", ephemeral=True)
        await self.bot.db.claim_ticket(interaction.channel_id, interaction.user.id)
        await interaction.response.send_message(
            f"✋ {interaction.user.mention} استلم التذكرة.")


async def setup(bot: commands.Bot):
    await bot.add_cog(Tickets(bot))
