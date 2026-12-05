import os
import asyncio
import logging
from pathlib import Path

import discord
from discord.ext import commands

from database import Database

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
)
log = logging.getLogger("bot")

TOKEN = os.getenv("TOKEN")
GUILD_ID = os.getenv("GUILD_ID")  # اختياري: لتحديث الأوامر فوراً

intents = discord.Intents.default()
intents.members = True


class MyBot(commands.Bot):
    def __init__(self):
        super().__init__(
            command_prefix=commands.when_mentioned,
            intents=intents,
            help_command=None,
        )
        self.db = Database()

    async def setup_hook(self):
        await self.db.connect()

        for file in sorted(Path("cogs").glob("*.py")):
            if file.name.startswith("_"):
                continue
            try:
                await self.load_extension(f"cogs.{file.stem}")
                log.info(f"تم تحميل: {file.name}")
            except Exception:
                log.exception(f"فشل تحميل: {file.name}")

        if GUILD_ID:
            guild = discord.Object(id=int(GUILD_ID))
            self.tree.copy_global_to(guild=guild)
            await self.tree.sync(guild=guild)
        else:
            await self.tree.sync()

    async def on_ready(self):
        log.info(f"البوت اشتغل: {self.user} ({self.user.id})")

    async def close(self):
        await self.db.close()
        await super().close()


async def main():
    if not TOKEN:
        raise RuntimeError("متغير TOKEN غير موجود في الاستضافة")
    async with MyBot() as bot:
        await bot.start(TOKEN)


if __name__ == "__main__":
    asyncio.run(main())
