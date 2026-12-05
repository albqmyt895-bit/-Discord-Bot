import re
from datetime import datetime, timedelta, timezone

import discord
from discord import app_commands
from discord.ext import commands

ACTIONS = {
    "warn": ("⚠️", "تحذير", discord.Color.from_rgb(255, 204, 0)),
    "timeout": ("🔇", "كتم", discord.Color.gold()),
    "untimeout": ("🔊", "فك كتم", discord.Color.green()),
    "kick": ("👢", "طرد", discord.Color.orange()),
    "ban": ("🔨", "حظر", discord.Color.red()),
    "unban": ("✅", "فك حظر", discord.Color.green()),
}

UNITS = {"m": 60, "h": 3600, "d": 86400, "w": 604800}
MAX_TIMEOUT = timedelta(days=28)


# ================= أدوات مساعدة =================
def parse_duration(text: str) -> timedelta | None:
    text = text.lower().replace(" ", "")
    if not re.fullmatch(r"(?:\d+[mhdw])+", text):
        return None
    secs = sum(int(n) * UNITS[u] for n, u in re.findall(r"(\d+)([mhdw])", text))
    td = timedelta(seconds=secs)
    return td if timedelta(0) < td <= MAX_TIMEOUT else None


def fmt_duration(td: timedelta) -> str:
    s = int(td.total_seconds())
    parts = []
    for name, sec in (("يوم", 86400), ("ساعة", 3600), ("دقيقة", 60)):
        if s >= sec:
            n, s = divmod(s, sec)
            parts.append(f"{n} {name}")
    return " و".join(parts)


def to_dt(s: str) -> datetime:
    return datetime.strptime(s, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)


def member_card(member: discord.Member, title: str, color: discord.Color) -> discord.Embed:
    e = discord.Embed(title=title, color=color)
    e.set_thumbnail(url=member.display_avatar.url)
    e.add_field(name="العضو", value=f"{member.mention}\n`{member.id}`")
    e.add_field(name="أعلى رتبة", value=member.top_role.mention)
    if member.joined_at:
        e.add_field(name="انضم", value=discord.utils.format_dt(member.joined_at, "R"))
    e.add_field(name="عمر الحساب", value=discord.utils.format_dt(member.created_at, "R"))
    return e


def case_embed(case: dict) -> discord.Embed:
    emoji, name, color = ACTIONS[case["action"]]
    e = discord.Embed(
        title=f"{emoji} القضية #{case['case_no']} • {name}",
        color=color,
        timestamp=to_dt(case["created_at"]),
    )
    e.add_field(name="العضو", value=f"<@{case['user_id']}>\n`{case['user_id']}`")
    e.add_field(name="المشرف", value=f"<@{case['mod_id']}>")
    if case["duration"]:
        e.add_field(name="المدة", value=case["duration"])
    e.add_field(name="السبب", value=case["reason"] or "بدون سبب", inline=False)
    return e


def case_line(c: dict) -> str:
    emoji, name, _ = ACTIONS[c["action"]]
    ts = discord.utils.format_dt(to_dt(c["created_at"]), "R")
    reason = (c["reason"] or "بدون سبب")[:60]
    return f"`#{c['case_no']}` {emoji} **{name}** • {ts}\n└ {reason}"


async def notify(user: discord.abc.User, guild: discord.Guild,
                 action: str, reason: str, duration: str | None = None):
    emoji, name, color = ACTIONS[action]
    e = discord.Embed(title=f"{emoji} {name} • {guild.name}", color=color)
    e.add_field(name="السبب", value=reason, inline=False)
    if duration:
        e.add_field(name="المدة", value=duration)
    if guild.icon:
        e.set_thumbnail(url=guild.icon.url)
    try:
        await user.send(embed=e)
    except (discord.Forbidden, discord.HTTPException):
        pass


# ================= الأزرار والنوافذ =================
class ConfirmView(discord.ui.View):
    def __init__(self, author: discord.abc.User):
        super().__init__(timeout=30)
        self.author = author
        self.confirmed: bool | None = None

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.author.id:
            await interaction.response.send_message("❌ هذا الزر مو لك.", ephemeral=True)
            return False
        return True

    @discord.ui.button(label="تأكيد", style=discord.ButtonStyle.danger, emoji="✔️")
    async def confirm(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.confirmed = True
        self.stop()
        await interaction.response.defer()

    @discord.ui.button(label="إلغاء", style=discord.ButtonStyle.secondary, emoji="✖️")
    async def cancel(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.confirmed = False
        self.stop()
        await interaction.response.defer()


class ActionModal(discord.ui.Modal):
    def __init__(self, cog: "Moderation", member: discord.Member, action: str):
        emoji, name, _ = ACTIONS[action]
        super().__init__(title=f"{emoji} {name} {member.display_name}"[:45])
        self.cog, self.member, self.action = cog, member, action
        self.duration = None
        if action == "timeout":
            self.duration = discord.ui.TextInput(
                label="المدة (10m / 2h / 1d)", max_length=20)
            self.add_item(self.duration)
        self.reason = discord.ui.TextInput(
            label="السبب", required=False, max_length=300,
            style=discord.TextStyle.paragraph)
        self.add_item(self.reason)

    async def on_submit(self, interaction: discord.Interaction):
        reason = self.reason.value.strip() or "بدون سبب"
        if self.action == "warn":
            await self.cog.do_warn(interaction, self.member, reason)
        elif self.action == "kick":
            await self.cog.do_kick(interaction, self.member, reason)
        elif self.action == "ban":
            await self.cog.do_ban(interaction, self.member, reason)
        elif self.action == "timeout":
            await self.cog.do_timeout(interaction, self.member, self.duration.value, reason)


class ModPanel(discord.ui.View):
    def __init__(self, cog: "Moderation", author: discord.abc.User, member: discord.Member):
        super().__init__(timeout=180)
        self.cog, self.author, self.member = cog, author, member

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.author.id:
            await interaction.response.send_message("❌ هذي اللوحة مو لك.", ephemeral=True)
            return False
        return True

    @discord.ui.button(label="تحذير", emoji="⚠️", style=discord.ButtonStyle.secondary)
    async def warn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(ActionModal(self.cog, self.member, "warn"))

    @discord.ui.button(label="كتم", emoji="🔇", style=discord.ButtonStyle.secondary)
    async def timeout_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(ActionModal(self.cog, self.member, "timeout"))

    @discord.ui.button(label="طرد", emoji="👢", style=discord.ButtonStyle.danger)
    async def kick(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(ActionModal(self.cog, self.member, "kick"))

    @discord.ui.button(label="حظر", emoji="🔨", style=discord.ButtonStyle.danger)
    async def ban(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(ActionModal(self.cog, self.member, "ban"))

    @discord.ui.button(label="السجل", emoji="📋", style=discord.ButtonStyle.primary, row=1)
    async def history(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.cog.show_history(interaction, self.member)


# ================= الكوج =================
class Moderation(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    # ---------- فحوصات ----------
    def check(self, interaction: discord.Interaction, perm: str,
              member: discord.Member | None = None) -> str | None:
        guild = interaction.guild
        if not getattr(interaction.user.guild_permissions, perm):
            return "❌ ما عندك صلاحية لهذا الأمر."
        if not getattr(guild.me.guild_permissions, perm):
            return "❌ البوت ما عنده الصلاحية المطلوبة."
        if member is not None:
            if member.id == interaction.user.id:
                return "❌ ما تقدر تنفذها على نفسك."
            if member.id == self.bot.user.id:
                return "❌ ما أقدر أنفذها على نفسي 😅"
            if member.id == guild.owner_id:
                return "❌ ما تقدر تنفذها على مالك السيرفر."
            if interaction.user.id != guild.owner_id and member.top_role >= interaction.user.top_role:
                return "❌ رتبة العضو أعلى منك أو تساويك."
            if member.top_role >= guild.me.top_role:
                return "❌ رتبة العضو أعلى من رتبة البوت."
        return None

    # ---------- السجل والتسجيل ----------
    async def record(self, interaction: discord.Interaction, user_id: int,
                     action: str, reason: str, duration: str | None = None) -> dict:
        db = self.bot.db
        case_no = await db.add_case(
            interaction.guild_id, user_id, interaction.user.id, action, reason, duration)
        case = await db.get_case(interaction.guild_id, case_no)
        await self.send_log(interaction.guild, case)
        return case

    async def send_log(self, guild: discord.Guild, case: dict):
        cfg = await self.bot.db.get_config("mod_config", guild.id)
        channel = guild.get_channel(cfg["log_channel_id"]) if cfg["log_channel_id"] else None
        if channel:
            try:
                await channel.send(embed=case_embed(case))
            except discord.HTTPException:
                pass

    async def confirm(self, interaction: discord.Interaction, member: discord.Member,
                      title: str, reason: str, color: discord.Color) -> bool:
        view = ConfirmView(interaction.user)
        card = member_card(member, title, color)
        card.add_field(name="السبب", value=reason, inline=False)
        await interaction.response.send_message(embed=card, view=view, ephemeral=True)
        await view.wait()
        if not view.confirmed:
            await interaction.edit_original_response(
                content="تم الإلغاء.", embed=None, view=None)
            return False
        await interaction.edit_original_response(
            content="⏳ جاري التنفيذ...", embed=None, view=None)
        return True

    async def announce(self, interaction: discord.Interaction, case: dict,
                       thumb: str | None = None, edit: bool = False):
        e = case_embed(case)
        if thumb:
            e.set_thumbnail(url=thumb)
        await interaction.followup.send(embed=e)
        if edit:
            await interaction.edit_original_response(content="✅ تم التنفيذ.")

    async def fail(self, interaction: discord.Interaction):
        await interaction.edit_original_response(
            content="⚠️ ما قدرت أنفذ الأمر، تأكد من صلاحيات ورتبة البوت.",
            embed=None, view=None)

    # ---------- منطق الأوامر ----------
    async def do_warn(self, interaction, member, reason):
        if err := self.check(interaction, "moderate_members", member):
            return await interaction.response.send_message(err, ephemeral=True)
        await interaction.response.defer()
        await notify(member, interaction.guild, "warn", reason)
        case = await self.record(interaction, member.id, "warn", reason)
        await self.announce(interaction, case, member.display_avatar.url)

    async def do_kick(self, interaction, member, reason):
        if err := self.check(interaction, "kick_members", member):
            return await interaction.response.send_message(err, ephemeral=True)
        if not await self.confirm(interaction, member, "⚠️ تأكيد الطرد",
                                  reason, discord.Color.orange()):
            return
        await notify(member, interaction.guild, "kick", reason)
        try:
            await member.kick(reason=f"{interaction.user}: {reason}")
        except discord.HTTPException:
            return await self.fail(interaction)
        case = await self.record(interaction, member.id, "kick", reason)
        await self.announce(interaction, case, member.display_avatar.url, edit=True)

    async def do_ban(self, interaction, member, reason, delete_days: int = 0):
        if err := self.check(interaction, "ban_members", member):
            return await interaction.response.send_message(err, ephemeral=True)
        if not await self.confirm(interaction, member, "⚠️ تأكيد الحظر",
                                  reason, discord.Color.red()):
            return
        await notify(member, interaction.guild, "ban", reason)
        try:
            await member.ban(reason=f"{interaction.user}: {reason}",
                             delete_message_seconds=delete_days * 86400)
        except discord.HTTPException:
            return await self.fail(interaction)
        case = await self.record(interaction, member.id, "ban", reason)
        await self.announce(interaction, case, member.display_avatar.url, edit=True)

    async def do_timeout(self, interaction, member, duration_text, reason):
        if err := self.check(interaction, "moderate_members", member):
            return await interaction.response.send_message(err, ephemeral=True)
        td = parse_duration(duration_text)
        if td is None:
            return await interaction.response.send_message(
                "❌ المدة غلط. أمثلة: `10m` `2h` `3d` `1d12h` (الحد الأقصى 28 يوم)",
                ephemeral=True)
        await interaction.response.defer()
        try:
            await member.timeout(td, reason=f"{interaction.user}: {reason}")
        except discord.HTTPException:
            return await self.fail(interaction)
        text = fmt_duration(td)
        await notify(member, interaction.guild, "timeout", reason, text)
        case = await self.record(interaction, member.id, "timeout", reason, text)
        await self.announce(interaction, case, member.display_avatar.url)

    async def show_history(self, interaction: discord.Interaction, user: discord.abc.User):
        if err := self.check(interaction, "moderate_members"):
            return await interaction.response.send_message(err, ephemeral=True)
        cases = await self.bot.db.get_user_cases(interaction.guild_id, user.id)
        e = discord.Embed(title=f"📋 سجل {user.display_name}", color=discord.Color.blurple())
        e.set_thumbnail(url=user.display_avatar.url)
        if not cases:
            e.description = "✨ سجل نظيف، ما عليه أي عقوبات."
        else:
            counts: dict[str, int] = {}
            for c in cases:
                counts[c["action"]] = counts.get(c["action"], 0) + 1
            e.add_field(name="الملخص",
                        value=" • ".join(f"{ACTIONS[a][0]} {n}" for a, n in counts.items()),
                        inline=False)
            e.description = "\n".join(case_line(c) for c in cases[:8])
            if len(cases) > 8:
                e.set_footer(text=f"آخر 8 من {len(cases)} • /case رقم للتفاصيل")
        await interaction.response.send_message(embed=e, ephemeral=True)

    # ================= الأوامر =================
    @app_commands.command(name="warn", description="تحذير عضو")
    @app_commands.describe(member="العضو", reason="السبب")
    @app_commands.default_permissions(moderate_members=True)
    @app_commands.guild_only()
    async def warn(self, interaction: discord.Interaction,
                   member: discord.Member, reason: str = "بدون سبب"):
        await self.do_warn(interaction, member, reason)

    @app_commands.command(name="kick", description="طرد عضو")
    @app_commands.describe(member="العضو", reason="السبب")
    @app_commands.default_permissions(kick_members=True)
    @app_commands.guild_only()
    async def kick(self, interaction: discord.Interaction,
                   member: discord.Member, reason: str = "بدون سبب"):
        await self.do_kick(interaction, member, reason)

    @app_commands.command(name="ban", description="حظر عضو")
    @app_commands.describe(member="العضو", reason="السبب",
                           delete_days="حذف رسائله من آخر كم يوم (0-7)")
    @app_commands.default_permissions(ban_members=True)
    @app_commands.guild_only()
    async def ban(self, interaction: discord.Interaction, member: discord.Member,
                  reason: str = "بدون سبب",
                  delete_days: app_commands.Range[int, 0, 7] = 0):
        await self.do_ban(interaction, member, reason, delete_days)

    @app_commands.command(name="unban", description="فك حظر عضو")
    @app_commands.describe(user="اكتب اسم المحظور أو الآيدي", reason="السبب")
    @app_commands.default_permissions(ban_members=True)
    @app_commands.guild_only()
    async def unban(self, interaction: discord.Interaction,
                    user: str, reason: str = "بدون سبب"):
        if err := self.check(interaction, "ban_members"):
            return await interaction.response.send_message(err, ephemeral=True)
        try:
            entry = await interaction.guild.fetch_ban(discord.Object(id=int(user)))
        except (ValueError, discord.NotFound):
            return await interaction.response.send_message(
                "❌ الآيدي غلط أو العضو مو محظور.", ephemeral=True)
        await interaction.response.defer()
        try:
            await interaction.guild.unban(entry.user, reason=f"{interaction.user}: {reason}")
        except discord.HTTPException:
            return await self.fail(interaction)
        case = await self.record(interaction, entry.user.id, "unban", reason)
        await self.announce(interaction, case, entry.user.display_avatar.url)

    @unban.autocomplete("user")
    async def unban_autocomplete(self, interaction: discord.Interaction, current: str):
        results = []
        try:
            async for entry in interaction.guild.bans(limit=200):
                name = str(entry.user)
                if current.lower() in name.lower() or current in str(entry.user.id):
                    results.append(app_commands.Choice(name=name[:100], value=str(entry.user.id)))
                if len(results) >= 25:
                    break
        except discord.HTTPException:
            pass
        return results

    @app_commands.command(name="timeout", description="كتم عضو مؤقتاً")
    @app_commands.describe(member="العضو", duration="المدة: 10m أو 2h أو 3d أو 1d12h",
                           reason="السبب")
    @app_commands.default_permissions(moderate_members=True)
    @app_commands.guild_only()
    async def timeout(self, interaction: discord.Interaction, member: discord.Member,
                      duration: str, reason: str = "بدون سبب"):
        await self.do_timeout(interaction, member, duration, reason)

    @app_commands.command(name="untimeout", description="فك الكتم عن عضو")
    @app_commands.describe(member="العضو", reason="السبب")
    @app_commands.default_permissions(moderate_members=True)
    @app_commands.guild_only()
    async def untimeout(self, interaction: discord.Interaction,
                        member: discord.Member, reason: str = "بدون سبب"):
        if err := self.check(interaction, "moderate_members", member):
            return await interaction.response.send_message(err, ephemeral=True)
        if not member.is_timed_out():
            return await interaction.response.send_message(
                "❌ العضو مو مكتوم.", ephemeral=True)
        await interaction.response.defer()
        try:
            await member.timeout(None, reason=f"{interaction.user}: {reason}")
        except discord.HTTPException:
            return await self.fail(interaction)
        case = await self.record(interaction, member.id, "untimeout", reason)
        await self.announce(interaction, case, member.display_avatar.url)

    @app_commands.command(name="clear", description="مسح رسائل من الروم")
    @app_commands.describe(amount="عدد الرسائل (1-100)")
    @app_commands.default_permissions(manage_messages=True)
    @app_commands.guild_only()
    async def clear(self, interaction: discord.Interaction,
                    amount: app_commands.Range[int, 1, 100]):
        if err := self.check(interaction, "manage_messages"):
            return await interaction.response.send_message(err, ephemeral=True)
        await interaction.response.defer(ephemeral=True)
        deleted = await interaction.channel.purge(limit=amount)
        await interaction.followup.send(f"🧹 تم مسح {len(deleted)} رسالة", ephemeral=True)

    # ---------- السجل والقضايا ----------
    @app_commands.command(name="history", description="سجل عقوبات عضو")
    @app_commands.describe(user="العضو")
    @app_commands.default_permissions(moderate_members=True)
    @app_commands.guild_only()
    async def history(self, interaction: discord.Interaction, user: discord.User):
        await self.show_history(interaction, user)

    @app_commands.command(name="case", description="تفاصيل قضية برقمها")
    @app_commands.describe(number="رقم القضية")
    @app_commands.default_permissions(moderate_members=True)
    @app_commands.guild_only()
    async def case(self, interaction: discord.Interaction, number: int):
        if err := self.check(interaction, "moderate_members"):
            return await interaction.response.send_message(err, ephemeral=True)
        case = await self.bot.db.get_case(interaction.guild_id, number)
        if not case:
            return await interaction.response.send_message(
                "❌ ما فيه قضية بهذا الرقم.", ephemeral=True)
        await interaction.response.send_message(embed=case_embed(case), ephemeral=True)

    @app_commands.command(name="modlog", description="تحديد روم سجل العقوبات")
    @app_commands.describe(channel="الروم")
    @app_commands.default_permissions(manage_guild=True)
    @app_commands.guild_only()
    async def modlog(self, interaction: discord.Interaction, channel: discord.TextChannel):
        if err := self.check(interaction, "manage_guild"):
            return await interaction.response.send_message(err, ephemeral=True)
        await self.bot.db.set_config("mod_config", interaction.guild_id,
                                     log_channel_id=channel.id)
        await interaction.response.send_message(
            f"✅ تم تحديد {channel.mention} كروم سجل العقوبات.", ephemeral=True)

    # ---------- اللوحة ----------
    @app_commands.command(name="mod", description="لوحة التحكم بعضو")
    @app_commands.describe(member="العضو")
    @app_commands.default_permissions(moderate_members=True)
    @app_commands.guild_only()
    async def mod(self, interaction: discord.Interaction, member: discord.Member):
        if err := self.check(interaction, "moderate_members", member):
            return await interaction.response.send_message(err, ephemeral=True)
        card = member_card(member, "🛡️ لوحة الإشراف", discord.Color.blurple())
        await interaction.response.send_message(
            embed=card, view=ModPanel(self, interaction.user, member), ephemeral=True)


async def setup(bot: commands.Bot):
    await bot.add_cog(Moderation(bot))
