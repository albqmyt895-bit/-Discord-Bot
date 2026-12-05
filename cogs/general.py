import logging

import discord
from discord import app_commands
from discord.ext import commands

log = logging.getLogger("bot")


class General(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    async def cog_load(self):
        self.bot.tree.on_error = self.on_tree_error

    async def on_tree_error(self, interaction: discord.Interaction,
                            error: app_commands.AppCommandError):
        if isinstance(error, app_commands.MissingPermissions):
            msg = "❌ ما عندك صلاحية لهذا الأمر."
        elif isinstance(error, app_commands.BotMissingPermissions):
            msg = "❌ البوت ما عنده صلاحيات كافية."
        elif isinstance(error, app_commands.CommandOnCooldown):
            msg = f"⏳ انتظر {error.retry_after:.1f} ثانية."
        else:
            log.error("خطأ في أمر", exc_info=error)
            msg = "⚠️ صار خطأ غير متوقع."

        if interaction.response.is_done():
            await interaction.followup.send(msg, ephemeral=True)
        else:
            await interaction.response.send_message(msg, ephemeral=True)

    @commands.Cog.listener()
    async def on_ready(self):
        await self.bot.change_presence(activity=discord.Game(name="/mod"))

    @app_commands.command(name="ping", description="سرعة البوت")
    async def ping(self, interaction: discord.Interaction):
        ms = round(self.bot.latency * 1000)
        await interaction.response.send_message(f"🏓 {ms}ms")


async def setup(bot: commands.Bot):
    await bot.add_cog(General(bot))
