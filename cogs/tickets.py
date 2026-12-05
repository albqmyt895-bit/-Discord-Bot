import asyncio
import html
import io
import logging
import os
import time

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
ORDER = ("claim", "close", "add", "remove", "mention")
MENTION_COOLDOWN = 300

TRANSCRIPT_CSS = (
    "body{font-family:Tahoma,sans-serif;background:#0d0708;color:#eee;margin:0;padding:20px}"
    "h1{color:#c8a45d}.m{display:flex;gap:10px;padding:10px;border-bottom:1px solid #2a1a1d}"
    ".m img{width:40px;height:40px;border-radius:50%}small{color:#999;margin-inline-start:8px}"
    ".emb{border-inline-start:4px solid #a30d26;background:#1a0f12;padding:8px;margin-top:6px;"
    "border-radius:6px}a{color:#c8a45d}"
)


# ================= أدوات =================
def abs_url(img: str) -> str | None:
    if not img:
        return None
    return BASE_URL + img if img.startswith("/") else img


def hex_color(s: str) -> int:
    try:
        return int(s.lstrip("#"), 16)
    except ValueError:
        return 0xB3121B


def perm_ow(guild: discord.Guild, **perms) -> discord.PermissionOverwrite:
    """صلاحيات القناة، ويتخطى اللي ما عند البوت"""
    me = guild.me.guild_permissions
    if me.administrator:
        return discord.PermissionOverwrite(**perms)
    return discord.PermissionOverwrite(**{k: v for k, v in perms.items() if getattr(me, k)})


def is_support(member: discord.Member, s: dict) -> bool:
    return (member.guild_permissions.administrator
            or any(r.id in s["support_roles"] for r in member.roles))


def find_btn(s: dict, bid: str) -> dict | None:
    return next((b for b in s["panel_buttons"] if b["id"] == bid), None)


def info_text(s: dict, t: dict, channel: discord.abc.GuildChannel) -> str:
    staff = f"<@{t['claimed_by']}>" if t.get("claimed_by") else "لم يتم الاستلام"
    status = "مفتوحة" if t.get("status") == "open" else "مغلقة"
    text = s["info"]
    for k, v in {
        "{user}": f"<@{t['user_id']}>",
        "{type}": t.get("ttype") or "-",
        "{staff}": staff,
        "{status}": status,
        "{time}": discord.utils.format_dt(channel.created_at, "F"),
    }.items():
        text = text.replace(k, v)
    return text[:4000]


def build_transcript(guild: discord.Guild, t: dict, messages: list) -> bytes:
    rows = []
    for m in messages:
        body = html.escape(m.content or "").replace("\n", "<br>")
        extra = ""
        for emb in m.embeds:
            parts = [emb.title or "", emb.description or ""]
            parts += [f"{f.name}: {f.value}" for f in emb.fields]
            txt = "<br>".join(html.escape(p).replace("\n", "<br>") for p in parts if p)
            if txt:
                extra += f'<div class="emb">{txt}</div>'
        for a in m.attachments:
            extra += f'<div>📎 <a href="{html.escape(a.url)}">{html.escape(a.filename)}</a></div>'
        stamp = m.created_at.strftime("%Y-%m-%d %H:%M")
        rows.append(
            f'<div class="m"><img src="{html.escape(m.author.display_avatar.url)}" alt="">'
            f'<div><b>{html.escape(m.author.display_name)}</b><small>{stamp} UTC</small>'
            f'<div>{body}</div>{extra}</div></div>')
    num = f"{(t.get('number') or 0):04d}"
    doc = (
        '<!doctype html><html lang="ar" dir="rtl"><head><meta charset="utf-8">'
        f"<title>ticket-{num}</title><style>{TRANSCRIPT_CSS}</style></head><body>"
        f"<h1>تذكرة #{num} • {html.escape(guild.name)}</h1>{''.join(rows)}</body></html>"
    )
    return doc.encode("utf-8")


# ================= الأزرار الدائمة =================
class TicketButton(discord.ui.DynamicItem[discord.ui.Button],
                   template=r"tk:(?P<kind>[a-z]+):(?P<i>[a-z0-9]+)"):
    def __init__(self, kind: str, i: str, label, emoji, style, disabled: bool = False):
        super().__init__(discord.ui.Button(
            label=label or None, emoji=emoji or None, style=style,
            custom_id=f"tk:{kind}:{i}", disabled=disabled))
        self.kind, self.i = kind, i

    @classmethod
    async def from_custom_id(cls, interaction: discord.Interaction,
                             item: discord.ui.Button, match, /):
        return cls(match["kind"], match["i"], item.label, item.emoji, item.style)

    async def callback(self, interaction: discord.Interaction):
        cog = interaction.client.get_cog("Tickets")
        if cog is None or interaction.guild is None:
            return await interaction.response.send_message(
                "⚠️ النظام غير متاح حالياً.", ephemeral=True)
        fn = {
            "open": cog.on_open, "claim": cog.on_claim, "close": cog.on_close,
            "add": cog.on_add, "remove": cog.on_remove, "mention": cog.on_mention,
        }.get(self.kind)
        if fn is None:
            return await interaction.response.send_message("⚠️ زر غير معروف.", ephemeral=True)
        await fn(interaction, self.i)


def inside_view(s: dict, claimed: bool = False) -> discord.ui.View:
    view = discord.ui.View(timeout=None)
    for kind in ORDER:
        o = s["inside"][kind]
        if not o["on"]:
            continue
        view.add_item(TicketButton(
            kind, "0", o["label"], o["emoji"],
            STYLES.get(o["style"], discord.ButtonStyle.secondary),
            disabled=(kind == "claim" and claimed)))
    return view


# ================= نوافذ وقوائم =================
class SurveyModal(discord.ui.Modal):
    def __init__(self, cog: "Tickets", btn: dict):
        super().__init__(title=(btn["label"] or "التذكرة")[:45])
        self.cog, self.btn = cog, btn
        self.inputs: list[discord.ui.TextInput] = []
        for q in btn["survey"][:5]:
            ti = discord.ui.TextInput(label=q[:45], style=discord.TextStyle.paragraph,
                                      max_length=500)
            self.add_item(ti)
            self.inputs.append(ti)

    async def on_submit(self, interaction: discord.Interaction):
        await self.cog.create_ticket(
            interaction, self.btn, [(t.label, t.value) for t in self.inputs])


class ConfirmClose(discord.ui.View):
    def __init__(self, cog: "Tickets", author, channel, ticket: dict, s: dict):
        super().__init__(timeout=30)
        self.cog, self.author, self.channel = cog, author, channel
        self.ticket, self.s = ticket, s

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return interaction.user.id == self.author.id

    @discord.ui.button(label="تأكيد الإغلاق", style=discord.ButtonStyle.danger, emoji="🔒")
    async def yes(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.stop()
        await interaction.response.edit_message(
            content="⏳ جاري الإغلاق وإرسال النسخة...", view=None)
        await self.cog.finish_close(self.channel, interaction.user, self.ticket, self.s)

    @discord.ui.button(label="إلغاء", style=discord.ButtonStyle.secondary)
    async def no(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.stop()
        await interaction.response.edit_message(content="تم الإلغاء.", view=None)


class MemberPicker(discord.ui.View):
    def __init__(self, cog: "Tickets", channel, mode: str, author, ticket: dict, s: dict):
        super().__init__(timeout=60)
        self.cog, self.channel, self.mode = cog, channel, mode
        self.author, self.ticket, self.s = author, ticket, s
        self.sel = discord.ui.UserSelect(placeholder="اختر العضو", min_values=1, max_values=1)
        self.sel.callback = self.picked
        self.add_item(self.sel)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return interaction.user.id == self.author.id

    async def picked(self, interaction: discord.Interaction):
        guild = interaction.guild
        member = self.sel.values[0]
        if not isinstance(member, discord.Member):
            member = guild.get_member(member.id)
        if member is None or member.bot:
            return await interaction.response.edit_message(
                content="❌ اختر عضو من السيرفر (مو بوت).", view=None)
        try:
            if self.mode == "add":
                await self.channel.set_permissions(
                    member, overwrite=perm_ow(
                        guild, view_channel=True, send_messages=True,
                        read_message_history=True, attach_files=True, embed_links=True),
                    reason=f"إضافة بواسطة {self.author}")
                note = f"➕ {self.author.mention} أضاف {member.mention} للتذكرة."
            else:
                if member.id == self.ticket["user_id"] or is_support(member, self.s):
                    return await interaction.response.edit_message(
                        content="❌ ما تقدر تشيل صاحب التذكرة أو الإدارة.", view=None)
                await self.channel.set_permissions(
                    member, overwrite=None, reason=f"إزالة بواسطة {self.author}")
                note = f"➖ {self.author.mention} أزال {member.mention} من التذكرة."
        except (discord.Forbidden, discord.HTTPException):
            return await interaction.response.edit_message(
                content="⚠️ ما قدرت، تأكد إن البوت عنده صلاحية Manage Roles.", view=None)
        await interaction.response.edit_message(content="✅ تم.", view=None)
        await self.channel.send(note, allowed_mentions=discord.AllowedMentions.none())


# ================= الكوج =================
class Tickets(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.lock = asyncio.Lock()
        self.cool: dict[int, float] = {}

    async def cog_load(self):
        self.bot.add_dynamic_items(TicketButton)

    async def cog_unload(self):
        self.bot.remove_dynamic_items(TicketButton)

    # ---------- إرسال اللوحة (تستدعيها الصفحة) ----------
    async def send_panel(self, channel: discord.TextChannel, s: dict) -> str | None:
        perms = channel.permissions_for(channel.guild.me)
        if not (perms.view_channel and perms.send_messages and perms.embed_links):
            return "البوت ما عنده صلاحية الإرسال أو الـ Embed في هذا الروم."
        embed = discord.Embed(title=s["title"], description=s["description"] or None,
                              color=hex_color(s["color"]))
        if s["image"]:
            embed.set_image(url=abs_url(s["image"]))
        view = discord.ui.View(timeout=None)
        for i, b in enumerate(s["panel_buttons"][:6]):
            it = TicketButton("open", b["id"], b["label"], b["emoji"],
                              STYLES.get(b["style"], discord.ButtonStyle.primary))
            it.row = i // 3
            view.add_item(it)
        try:
            await channel.send(embed=embed, view=view)
        except discord.HTTPException:
            return "فشل الإرسال، تأكد من الإيموجي والصورة وصلاحيات البوت."
        return None

    async def send_log(self, guild: discord.Guild, s: dict, embed: discord.Embed):
        ch = guild.get_channel(s["log_channel_id"]) if s["log_channel_id"] else None
        if ch:
            try:
                await ch.send(embed=embed)
            except discord.HTTPException:
                pass

    async def open_ticket_of(self, interaction: discord.Interaction):
        t = await self.bot.db.get_ticket(interaction.channel_id)
        if not t or t["status"] != "open":
            await interaction.response.send_message("❌ هذي مو تذكرة مفتوحة.", ephemeral=True)
            return None, None
        s = await self.bot.db.get_ticket_settings(interaction.guild_id)
        return t, s

    # ---------- فتح تذكرة ----------
    async def on_open(self, interaction: discord.Interaction, bid: str):
        guild, user = interaction.guild, interaction.user
        s = await self.bot.db.get_ticket_settings(guild.id)
        btn = find_btn(s, bid)
        if btn is None:
            return await interaction.response.send_message(
                "❌ هذا الزر ما عاد متاح، اطلب من الإدارة ترسل اللوحة من جديد.", ephemeral=True)

        open_now = 0
        for t in await self.bot.db.get_open_tickets(guild.id, user.id):
            if guild.get_channel(t["channel_id"]) is None:
                await self.bot.db.close_ticket(t["channel_id"])
            else:
                open_now += 1
        if open_now >= s["max_open"]:
            return await interaction.response.send_message(
                f"❌ عندك {open_now} تذكرة مفتوحة، سكّرها أول.", ephemeral=True)

        if any(q.strip() for q in btn["survey"]):
            btn = {**btn, "survey": [q for q in btn["survey"] if q.strip()]}
            return await interaction.response.send_modal(SurveyModal(self, btn))
        await interaction.response.defer(ephemeral=True)
        await self.create_ticket(interaction, btn, [])

    async def create_ticket(self, interaction: discord.Interaction, btn: dict, answers: list):
        guild, user = interaction.guild, interaction.user
        if not interaction.response.is_done():
            await interaction.response.defer(ephemeral=True)
        s = await self.bot.db.get_ticket_settings(guild.id)

        std = dict(view_channel=True, send_messages=True, read_message_history=True,
                   attach_files=True, embed_links=True)
        overwrites = {
            guild.default_role: discord.PermissionOverwrite(view_channel=False),
            user: perm_ow(guild, **std),
            guild.me: perm_ow(guild, **std),
        }
        roles = []
        for rid in s["support_roles"]:
            role = guild.get_role(rid)
            if role:
                roles.append(role)
                overwrites[role] = perm_ow(guild, manage_messages=True, **std)

        category = guild.get_channel(s["category_id"]) if s["category_id"] else None
        if not isinstance(category, discord.CategoryChannel):
            category = None

        async with self.lock:
            number = await self.bot.db.next_ticket_number(guild.id)
            try:
                channel = await guild.create_text_channel(
                    name=f"ticket-{number:04d}", category=category,
                    overwrites=overwrites, topic=f"ticket:{user.id}",
                    reason=f"تذكرة {user}")
            except discord.HTTPException:
                return await interaction.followup.send(
                    "⚠️ ما قدرت أنشئ التذكرة، تأكد إن البوت عنده Manage Channels و Manage Roles.",
                    ephemeral=True)
            await self.bot.db.create_ticket(guild.id, channel.id, user.id, number, btn["label"])

        t = {"user_id": user.id, "claimed_by": None, "status": "open",
             "ttype": btn["label"], "number": number}
        embed = discord.Embed(title=s["title"], description=info_text(s, t, channel),
                              color=hex_color(s["color"]))
        for q, a in answers:
            embed.add_field(name=q, value=(a or "-")[:1024], inline=False)

        mentions = " ".join(r.mention for r in roles)
        try:
            await channel.send(
                content=f"{user.mention} {mentions}".strip(), embed=embed,
                view=inside_view(s),
                allowed_mentions=discord.AllowedMentions(users=True, roles=True))
        except discord.HTTPException:
            log.exception("فشل إرسال رسالة التذكرة")

        await interaction.followup.send(f"✅ تم فتح تذكرتك: {channel.mention}", ephemeral=True)
        await self.send_log(guild, s, discord.Embed(
            title=f"🟢 تذكرة جديدة #{number:04d}",
            description=f"{user.mention} فتح {channel.mention}\nالنوع: {btn['label']}",
            color=0x2ECC71))

    # ---------- استلام ----------
    async def on_claim(self, interaction: discord.Interaction, _):
        t, s = await self.open_ticket_of(interaction)
        if not t:
            return
        if not is_support(interaction.user, s):
            return await interaction.response.send_message(
                "❌ الاستلام للإدارة فقط.", ephemeral=True)
        if t["claimed_by"]:
            return await interaction.response.send_message(
                f"⚠️ التذكرة مستلمة من <@{t['claimed_by']}>", ephemeral=True)
        await self.bot.db.claim_ticket(interaction.channel_id, interaction.user.id)
        t["claimed_by"] = interaction.user.id

        msg = interaction.message
        emb = msg.embeds[0].copy() if msg.embeds else discord.Embed(color=hex_color(s["color"]))
        emb.description = info_text(s, t, interaction.channel)
        await interaction.response.edit_message(embed=emb, view=inside_view(s, claimed=True))
        await interaction.followup.send(f"✋ {interaction.user.mention} استلم التذكرة.")

    # ---------- إغلاق ----------
    async def on_close(self, interaction: discord.Interaction, _):
        t, s = await self.open_ticket_of(interaction)
        if not t:
            return
        if not is_support(interaction.user, s):
            return await interaction.response.send_message(
                "❌ الإغلاق للإدارة فقط.", ephemeral=True)
        view = ConfirmClose(self, interaction.user, interaction.channel, t, s)
        await interaction.response.send_message(
            "⚠️ متأكد تبي تقفل التذكرة؟\nبترسل نسخة منها للوق ولصاحب التذكرة ولك.",
            view=view, ephemeral=True)

    async def finish_close(self, channel: discord.TextChannel, closer: discord.Member,
                           t: dict, s: dict):
        guild = channel.guild
        await self.bot.db.close_ticket(channel.id, closer.id)
        try:
            await channel.send("🔒 تم إغلاق التذكرة، وبيتم حذف الروم بعد 5 ثواني...")
        except discord.HTTPException:
            pass

        messages = [m async for m in channel.history(limit=1000, oldest_first=True)]
        data = build_transcript(guild, t, messages)
        num = f"{(t.get('number') or 0):04d}"
        fname = f"ticket-{num}.html"

        embed = discord.Embed(title=f"🔴 تم إغلاق التذكرة #{num}", color=0xE74C3C)
        embed.add_field(name="صاحب التذكرة", value=f"<@{t['user_id']}>")
        embed.add_field(name="أغلقها", value=closer.mention)
        embed.add_field(name="المسؤول",
                        value=f"<@{t['claimed_by']}>" if t.get("claimed_by") else "لم يتم الاستلام")
        embed.add_field(name="النوع", value=t.get("ttype") or "-")
        embed.add_field(name="عدد الرسائل", value=str(len(messages)))
        embed.set_footer(text=guild.name)

        async def deliver(dest):
            try:
                await dest.send(embed=embed,
                                file=discord.File(io.BytesIO(data), filename=fname))
            except (discord.Forbidden, discord.HTTPException):
                pass

        log_ch = guild.get_channel(s["log_channel_id"]) if s["log_channel_id"] else None
        if log_ch:
            await deliver(log_ch)
        for uid in {t["user_id"], closer.id}:
            user = guild.get_member(uid)
            if user is None:
                try:
                    user = await self.bot.fetch_user(uid)
                except discord.HTTPException:
                    continue
            await deliver(user)

        await asyncio.sleep(5)
        try:
            await channel.delete(reason=f"أغلقها {closer}")
        except discord.HTTPException:
            pass

    # ---------- إضافة / إزالة عضو ----------
    async def pick_member(self, interaction: discord.Interaction, mode: str):
        t, s = await self.open_ticket_of(interaction)
        if not t:
            return
        if not is_support(interaction.user, s):
            return await interaction.response.send_message(
                "❌ هذا الزر للإدارة فقط.", ephemeral=True)
        view = MemberPicker(self, interaction.channel, mode, interaction.user, t, s)
        text = "اختر العضو اللي تبي تضيفه:" if mode == "add" else "اختر العضو اللي تبي تشيله:"
        await interaction.response.send_message(text, view=view, ephemeral=True)

    async def on_add(self, interaction: discord.Interaction, _):
        await self.pick_member(interaction, "add")

    async def on_remove(self, interaction: discord.Interaction, _):
        await self.pick_member(interaction, "remove")

    # ---------- منشن الإدارة ----------
    async def on_mention(self, interaction: discord.Interaction, _):
        t, s = await self.open_ticket_of(interaction)
        if not t:
            return
        user = interaction.user
        if user.id != t["user_id"] and not is_support(user, s):
            return await interaction.response.send_message("❌ ما تقدر.", ephemeral=True)
        roles = [r for r in (interaction.guild.get_role(i) for i in s["support_roles"]) if r]
        if not roles:
            return await interaction.response.send_message(
                "⚠️ ما انحددت رتب إدارة لهذا السيرفر.", ephemeral=True)
        now = time.time()
        wait = MENTION_COOLDOWN - (now - self.cool.get(interaction.channel_id, 0))
        if wait > 0:
            return await interaction.response.send_message(
                f"⏳ انتظر {int(wait)} ثانية قبل المنشن الجاي.", ephemeral=True)
        self.cool[interaction.channel_id] = now
        await interaction.response.send_message(
            f"🔔 {user.mention} يطلب الإدارة: " + " ".join(r.mention for r in roles),
            allowed_mentions=discord.AllowedMentions(users=True, roles=True))


async def setup(bot: commands.Bot):
    await bot.add_cog(Tickets(bot))
