import os
import asyncio
import logging
from pathlib import Path

import discord
import uvicorn
from discord.ext import commands

from database import Database
from dashboard import create_app

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
)
log = logging.getLogger("bot")

TOKEN = os.getenv("TOKEN")
PORT = int(os.getenv("SERVER_PORT") or os.getenv("PORT") or "25684")

intents = discord.Intents.default()
intents.members = True
intents.message_content = True


class MyBot(commands.Bot):
    def __init__(self):
        super().__init__(
            command_prefix=commands.when_mentioned,
            intents=intents,
            help_command=None,
        )
        self.db = Database()
        self.web = None

    async def setup_hook(self):
        await self.db.connect()
        if Path("cogs").is_dir():
            for file in sorted(Path("cogs").glob("*.py")):
                if file.name.startswith("_"):
                    continue
                try:
                    await self.load_extension(f"cogs.{file.stem}")
                    log.info(f"تم تحميل: {file.name}")
                except Exception:
                    log.exception(f"فشل تحميل: {file.name}")

        # مسح الأوامر القديمة من ديسكورد (احذف هذا الجزء بعد ما تشتغل مرة وحدة)
        try:
            self.tree.clear_commands(guild=None)
            await self.tree.sync()
            log.info("تم مسح الأوامر العامة")
        except discord.HTTPException:
            log.exception("فشل مسح الأوامر العامة")

    async def on_ready(self):
        log.info(f"البوت اشتغل: {self.user} ({self.user.id})")
        for g in self.guilds:
            try:
                self.tree.clear_commands(guild=g)
                await self.tree.sync(guild=g)
                log.info(f"تم مسح أوامر السيرفر: {g.name}")
            except discord.HTTPException:
                log.exception(f"فشل مسح أوامر {g.name}")

    async def close(self):
        await self.db.close()
        await super().close()


async def main():
    required = ["TOKEN", "CLIENT_ID", "CLIENT_SECRET", "SESSION_SECRET", "BASE_URL"]
    missing = [k for k in required if not os.getenv(k)]
    if missing:
        raise RuntimeError(f"متغيرات ناقصة في الاستضافة: {', '.join(missing)}")

    async with MyBot() as bot:
        bot.web = create_app(bot)
        server = uvicorn.Server(
            uvicorn.Config(bot.web, host="0.0.0.0", port=PORT, log_level="info")
        )
        await asyncio.gather(bot.start(TOKEN), server.serve())


if __name__ == "__main__":
    asyncio.run(main())
