import asyncio
import re
import discord
from discord import app_commands
from discord.ext import commands
import yt_dlp

BASE_YTDL_OPTS = {
    "format": "bestaudio/best",
    "noplaylist": True,
    "quiet": True,
    "no_warnings": True,
    "source_address": "0.0.0.0",
}

SPEED_LEVELS = [1.0, 1.25, 1.5, 2.0]


def build_ffmpeg_options(speed: float) -> dict:
  if abs(speed - 1.0) < 1e-3:
    af_filter = ""
  else:
    af_filter = f' -af "atempo={speed}"'

  return {
      "before_options": (
          "-reconnect 1 -reconnect_streamed 1 -reconnect_delay_max 5"
      ),
      "options": f"-vn{af_filter}",
  }


def _tokenize(text: str) -> list[str]:
  cleaned = re.sub(r"[^\w\u0600-\u06FF\s]", " ", text.lower())
  return [w for w in cleaned.split() if len(w) > 1]


def _score_candidate(query: str, entry: dict) -> float:
  title = (entry.get("title") or "").lower()
  uploader = (entry.get("uploader") or entry.get("channel") or "").lower()
  duration = entry.get("duration") or 0

  q_lower = query.strip().lower()
  tokens = _tokenize(query)

  score = 0.0

  if q_lower and q_lower in title:
    score += 18.0

  for tok in tokens:
    if tok in title:
      score += 4.5
    elif tok in uploader:
      score += 1.5

  # تفضيل المقاطع ذات المدة المنطقية وتجنب المقاطع القصيرة جداً أو الطويلة جداً
  if 30 <= duration <= 720:
    score += 3.0
  elif duration and duration < 15:
    score -= 4.0

  # تقليل احتمالية اختيار مقاطع التجميعات الطويلة جداً إلا إذا طلبها المستخدم
  if duration and duration > 1800 and "mix" not in q_lower and "مكس" not in q_lower:
    score -= 3.5

  # تفضيل طفيف للنتائج الأولى في البحث النظيف
  return score


class MusicPlayer:

  def __init__(self, bot: commands.Bot, guild: discord.Guild):
    self.bot = bot
    self.guild = guild
    self.queue: asyncio.Queue[dict] = asyncio.Queue()
    self.current: dict | None = None
    self.speed: float = 1.0
    self.worker_task: asyncio.Task | None = None

  def ensure_worker(self):
    if self.worker_task is None or self.worker_task.done():
      self.worker_task = self.bot.loop.create_task(self._loop())

  async def _loop(self):
    while True:
      track = await self.queue.get()
      self.current = track
      vc = self.guild.voice_client

      if not vc or not vc.is_connected():
        self.current = None
        continue

      done_event = asyncio.Event()

      def _after(err: Exception | None):
        if err:
          print(f"Music playback error: {err}")
        self.bot.loop.call_soon_threadsafe(done_event.set)

      opts = build_ffmpeg_options(self.speed)
      source = discord.FFmpegPCMAudio(track["stream_url"], **opts)
      vc.play(source, after=_after)

      await done_event.wait()
      self.current = None


class SongInputModal(discord.ui.Modal):

  def __init__(self, cog: "MusicCog", target_voice: discord.VoiceChannel):
    super().__init__(title="إدخال الأغنية")
    self.cog = cog
    self.target_voice = target_voice

    self.song_input = discord.ui.TextInput(
        label="اسم الأغنية أو كلمات منها",
        placeholder="اكتب اسم الأغنية أو سطر/كلمات تتذكرها منها...",
        required=True,
        style=discord.TextStyle.paragraph,
        max_length=250,
    )
    self.add_item(self.song_input)

  async def on_submit(self, interaction: discord.Interaction):
    query = self.song_input.value.strip()
    if not query:
      await interaction.response.send_message(
          "⚠️ اكتب اسم الأغنية أو كلمات منها أولاً.", ephemeral=True
      )
      return

    await interaction.response.send_message(
        f"🔎 جاري البحث المكثف عن: **{query}**...", ephemeral=True
    )

    if not interaction.guild or not isinstance(interaction.user, discord.Member):
      return

    vc = interaction.guild.voice_client
    voice_ch = (
        interaction.user.voice.channel
        if interaction.user.voice and interaction.user.voice.channel
        else self.target_voice
    )

    if not vc or not vc.is_connected():
      vc = await voice_ch.connect()
    elif vc.channel != voice_ch:
      await vc.move_to(voice_ch)

    track = await self.cog.deep_search(query, interaction.user)
    if not track:
      await interaction.followup.send(
          "❌ ما لقيت نتيجة مطابقة بشكل كافٍ، جرّب توضح الاسم أو كلمات أكثر.",
          ephemeral=True,
      )
      return

    player = self.cog.get_player(interaction.guild)
    await player.queue.put(track)
    player.ensure_worker()

    embed = discord.Embed(
        title="🎵 تم اختيار الأغنية وإضافتها",
        description=f"[{track['title']}]({track['url']})",
        color=discord.Color.from_rgb(35, 130, 215),
    )
    embed.add_field(name="الروم الصوتي", value=voice_ch.mention, inline=True)
    embed.add_field(
        name="دقة المطابقة", value=f"{track['match_score']:.1f}", inline=True
    )
    embed.set_footer(text=f"طلب بواسطة {interaction.user.display_name}")

    await interaction.followup.send(embed=embed, ephemeral=True)


class VoiceDeckView(discord.ui.View):

  def __init__(self, cog: "MusicCog", voice_channel_id: int):
    super().__init__(timeout=None)
    self.cog = cog
    self.voice_channel_id = voice_channel_id

  def _get_voice_channel(
      self, interaction: discord.Interaction
  ) -> discord.VoiceChannel | None:
    if not interaction.guild:
      return None
    ch = interaction.guild.get_channel(self.voice_channel_id)
    return ch if isinstance(ch, discord.VoiceChannel) else None

  @discord.ui.button(
      label="إيقاف / استئناف",
      style=discord.ButtonStyle.secondary,
      emoji="⏯️",
      custom_id="haven_deck_toggle_pause",
      row=0,
  )
  async def toggle_pause_btn(
      self, interaction: discord.Interaction, button: discord.ui.Button
  ):
    vc = interaction.guild.voice_client if interaction.guild else None
    if not vc or not vc.is_connected():
      await interaction.response.send_message(
          "⚠️ البوت غير متصل بروم صوتي.", ephemeral=True
      )
      return

    if vc.is_playing():
      vc.pause()
      await interaction.response.send_message(
          "⏸️ تم إيقاف التشغيل مؤقتاً.", ephemeral=True
      )
    elif vc.is_paused():
      vc.resume()
      await interaction.response.send_message(
          "▶️ تم استئناف التشغيل.", ephemeral=True
      )
    else:
      await interaction.response.send_message(
          "⚠️ ما في شي شغال حالياً.", ephemeral=True
      )

  @discord.ui.button(
      label="تسريع",
      style=discord.ButtonStyle.primary,
      emoji="⏩",
      custom_id="haven_deck_speed",
      row=0,
  )
  async def speed_btn(
      self, interaction: discord.Interaction, button: discord.ui.Button
  ):
    if not interaction.guild:
      return
    player = self.cog.get_player(interaction.guild)
    idx = SPEED_LEVELS.index(player.speed) if player.speed in SPEED_LEVELS else 0
    next_speed = SPEED_LEVELS[(idx + 1) % len(SPEED_LEVELS)]
    player.speed = next_speed

    button.label = f"تسريع ({next_speed}x)"
    await interaction.response.edit_message(view=self)

    vc = interaction.guild.voice_client
    if vc and vc.is_playing() and player.current:
      # إعادة تشغيل المقطع الحالي بالسرعة الجديدة من البداية
      requeue_front = [player.current]
      while not player.queue.empty():
        try:
          requeue_front.append(player.queue.get_nowait())
          player.queue.task_done()
        except asyncio.QueueEmpty:
          break
      for item in requeue_front:
        await player.queue.put(item)
      vc.stop()

  @discord.ui.button(
      label="تخطي",
      style=discord.ButtonStyle.secondary,
      emoji="⏭️",
      custom_id="haven_deck_skip",
      row=0,
  )
  async def skip_btn(
      self, interaction: discord.Interaction, button: discord.ui.Button
  ):
    vc = interaction.guild.voice_client if interaction.guild else None
    if vc and (vc.is_playing() or vc.is_paused()):
      vc.stop()
      await interaction.response.send_message(
          "⏭️ تم تخطي الأغنية.", ephemeral=True
      )
    else:
      await interaction.response.send_message(
          "⚠️ لا توجد أغنية شغالة لتخطيها.", ephemeral=True
      )

  @discord.ui.button(
      label="خروج",
      style=discord.ButtonStyle.danger,
      emoji="🚪",
      custom_id="haven_deck_leave",
      row=0,
  )
  async def leave_btn(
      self, interaction: discord.Interaction, button: discord.ui.Button
  ):
    if not interaction.guild:
      return
    player = self.cog.players.get(interaction.guild.id)
    if player:
      while not player.queue.empty():
        try:
          player.queue.get_nowait()
          player.queue.task_done()
        except asyncio.QueueEmpty:
          break
      player.current = None

    vc = interaction.guild.voice_client
    if vc and vc.is_connected():
      await vc.disconnect()
      await interaction.response.send_message(
          "🚪 تم الخروج من الروم الصوتي.", ephemeral=True
      )
    else:
      await interaction.response.send_message(
          "⚠️ البوت ليس في روم صوتي.", ephemeral=True
      )

  @discord.ui.button(
      label="ادخل الأغنية",
      style=discord.ButtonStyle.success,
      emoji="🎶",
      custom_id="haven_deck_enter_song",
      row=1,
  )
  async def enter_song_btn(
      self, interaction: discord.Interaction, button: discord.ui.Button
  ):
    voice_ch = self._get_voice_channel(interaction)
    if not voice_ch:
      await interaction.response.send_message(
          "⚠️ الروم الصوتي غير متوفر حالياً.", ephemeral=True
      )
      return
    await interaction.response.send_modal(SongInputModal(self.cog, voice_ch))


class MusicCog(commands.Cog):

  def __init__(self, bot: commands.Bot):
    self.bot = bot
    self.players: dict[int, MusicPlayer] = {}

  async def deep_search(
      self, query: str, requester: discord.Member
  ) -> dict | None:
    loop = asyncio.get_running_loop()

    queries_to_try = [
        f"ytsearch8:{query}",
        f"ytsearch8:{query} lyrics",
        f"ytsearch8:{query} كلمات",
    ]

    def _search_and_pick():
      candidates: dict[str, dict] = {}
      with yt_dlp.YoutubeDL(BASE_YTDL_OPTS) as ydl:
        for q in queries_to_try:
          try:
            res = ydl.extract_info(q, download=False)
          except Exception:
            continue
          entries = res.get("entries") if isinstance(res, dict) else None
          if not entries:
            continue

          for idx, item in enumerate(entries):
            if not item or not item.get("webpage_url"):
              continue
            url = item["webpage_url"]
            base_score = _score_candidate(query, item) - (idx * 0.6)
            if url not in candidates or base_score > candidates[url]["score"]:
              candidates[url] = {
                  "info": item,
                  "score": base_score,
              }

      if not candidates:
        return None

      best_url = max(candidates.keys(), key=lambda u: candidates[u]["score"])
      best = candidates[best_url]
      info = best["info"]

      # استخراج الرابط الصوتي المباشر بأعلى دقة ممكنة للنتيجة الفائزة
      stream_url = info.get("url")
      if not stream_url:
        with yt_dlp.YoutubeDL(BASE_YTDL_OPTS) as ydl:
          full = ydl.extract_info(best_url, download=False)
          stream_url = full.get("url")

      if not stream_url:
        return None

      return {
          "title": info.get("title", query),
          "url": best_url,
          "stream_url": stream_url,
          "match_score": best["score"],
          "requester": requester,
      }

    return await loop.run_in_executor(None, _search_and_pick)

  def get_player(self, guild: discord.Guild) -> MusicPlayer:
    player = self.players.get(guild.id)
    if not player:
      player = MusicPlayer(self.bot, guild)
      self.players[guild.id] = player
    return player

  @app_commands.command(
      name="join", description="دخول الروم الصوتي وإرسال لوحة التحكم"
  )
  async def join(self, interaction: discord.Interaction):
    if not interaction.guild or not isinstance(interaction.user, discord.Member):
      await interaction.response.send_message(
          "⚠️ هذا الأمر يعمل داخل السيرفرات فقط.", ephemeral=True
      )
      return

    if not interaction.user.voice or not interaction.user.voice.channel:
      await interaction.response.send_message(
          "⚠️ ادخل روم صوتي أولاً عشان أدخل معك.", ephemeral=True
      )
      return

    voice_channel = interaction.user.voice.channel
    vc = interaction.guild.voice_client

    if not vc or not vc.is_connected():
      vc = await voice_channel.connect()
    elif vc.channel != voice_channel:
      await vc.move_to(voice_channel)

    player = self.get_player(interaction.guild)

    embed = discord.Embed(
        title="🎧 لوحة التحكم الصوتية — HAVEN",
        description=(
            f"تم الاتصال بـ {voice_channel.mention}.\n"
            "تحكم بالتشغيل أو اضغط **ادخل الأغنية** لكتابة اسم الأغنية أو"
            " كلمات منها."
        ),
        color=discord.Color.from_rgb(30, 32, 42),
    )
    embed.add_field(
        name="السرعة الحالية", value=f"`{player.speed}x`", inline=True
    )
    embed.set_footer(text="يتم البحث المكثف واختيار الأدق تلقائياً")

    await voice_channel.send(
        embed=embed, view=VoiceDeckView(self, voice_channel.id)
    )
    await interaction.response.send_message(
        f"✅ دخلت {voice_channel.mention} وأرسلت لوحة التحكم في شات الفويس.",
        ephemeral=True,
    )


async def setup(bot: commands.Bot):
  await bot.add_cog(MusicCog(bot))
