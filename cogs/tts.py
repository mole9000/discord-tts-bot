import os
import uuid
import asyncio
import time
import json

import discord
from discord.ext import commands, tasks
from discord import app_commands
import edge_tts


class TTS(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.settings_file = "tts_settings.json"
        self.user_settings = self.load_settings()

        # 每個伺服器最後一次使用 TTS bot 的時間
        self.last_used_time = {}

        # 1 小時沒人使用就離開語音頻道
        self.idle_timeout_seconds = 60 * 60

        # 啟動背景檢查任務
        self.auto_leave_checker.start()

    def cog_unload(self):
        self.auto_leave_checker.cancel()

    def load_settings(self):
        if not os.path.exists(self.settings_file):
            return {}

        with open(self.settings_file, "r", encoding="utf-8") as f:
            return json.load(f)

    def save_settings(self):
        with open(self.settings_file, "w", encoding="utf-8") as f:
            json.dump(self.user_settings, f, ensure_ascii=False, indent=2)

    def get_user_setting(self, user_id):
        user_id = str(user_id)

        default_setting = {
            "voice": "male",
            "rate": "+0%",
            "pitch": "+0Hz",
            "speaker_id": None,
        }

        saved_setting = self.user_settings.get(user_id, {})

        # 相容舊版設定：如果以前是用 "id" 存，轉成 "speaker_id"
        if "id" in saved_setting and "speaker_id" not in saved_setting:
            saved_setting["speaker_id"] = saved_setting["id"]

        return default_setting | saved_setting

    def update_user_setting(self, user_id, voice, rate, pitch, speaker_id):
        user_id = str(user_id)

        self.user_settings[user_id] = {
            "voice": voice,
            "rate": rate,
            "pitch": pitch,
            "speaker_id": speaker_id,
        }

        self.save_settings()

    def mark_used(self, guild_id):
        self.last_used_time[guild_id] = time.monotonic()

    @tasks.loop(minutes=1)
    async def auto_leave_checker(self):
        for voice_client in self.bot.voice_clients:
            guild_id = voice_client.guild.id

            last_used = self.last_used_time.get(guild_id)

            if last_used is None:
                self.last_used_time[guild_id] = time.monotonic()
                continue

            idle_time = time.monotonic() - last_used

            if idle_time >= self.idle_timeout_seconds and not voice_client.is_playing():
                await voice_client.disconnect()
                self.last_used_time.pop(guild_id, None)
                print(f"已因閒置超過 1 小時離開語音頻道：{voice_client.guild.name}")

    @auto_leave_checker.before_loop
    async def before_auto_leave_checker(self):
        await self.bot.wait_until_ready()

    @app_commands.command(name="join", description="讓機器人加入你目前的語音頻道")
    async def join(self, interaction: discord.Interaction):
        if interaction.user.voice is None:
            await interaction.response.send_message("你目前不在任何語音頻道。", ephemeral=True)
            return

        voice_channel = interaction.user.voice.channel

        if interaction.guild.voice_client is not None:
            await interaction.guild.voice_client.move_to(voice_channel)
        else:
            await voice_channel.connect()

        self.mark_used(interaction.guild.id)

        await interaction.response.send_message(f"已加入語音頻道：{voice_channel.name}")

    @app_commands.command(name="leave", description="讓機器人離開語音頻道")
    async def leave(self, interaction: discord.Interaction):
        voice_client = interaction.guild.voice_client

        if voice_client is None:
            await interaction.response.send_message("我目前沒有在語音頻道裡。", ephemeral=True)
            return

        await voice_client.disconnect()
        self.last_used_time.pop(interaction.guild.id, None)

        await interaction.response.send_message("已離開語音頻道。")

    @app_commands.command(name="say", description="把文字轉成語音並在語音頻道播放")
    @app_commands.describe(
        text="要讓機器人唸出的文字",
        voice="聲音，female 或 male。",
        rate="語速，例如 +20%、-10%、+0%。",
        pitch="音高，例如 +10Hz、-5Hz、+0Hz。",
        speaker_id="說話者名稱，例如維坪。輸入 None 可取消名稱。",
    )
    async def say(
        self,
        interaction: discord.Interaction,
        text: str,
        voice: str | None = None,
        rate: str | None = None,
        pitch: str | None = None,
        speaker_id: str | None = None,
    ):
        if interaction.user.voice is None:
            await interaction.response.send_message("你要先加入一個語音頻道。", ephemeral=True)
            return

        if len(text) > 100:
            await interaction.response.send_message("文字太長，請限制在 100 字以內。", ephemeral=True)
            return

        voice_map = {
            "female": "zh-TW-HsiaoYuNeural",
            "male": "zh-TW-YunJheNeural",
        }

        setting = self.get_user_setting(interaction.user.id)

        voice = voice if voice is not None else setting["voice"]
        rate = rate if rate is not None else setting["rate"]
        pitch = pitch if pitch is not None else setting["pitch"]

        # speaker_id 沒填：使用上次設定
        # speaker_id 輸入 None：取消說話者名稱
        # speaker_id 輸入其他文字：更新說話者名稱
        if speaker_id is None:
            speaker_id = setting["speaker_id"]
        elif speaker_id.lower() == "none":
            speaker_id = None

        if voice not in voice_map:
            await interaction.response.send_message("voice 只能填 female 或 male。", ephemeral=True)
            return

        self.update_user_setting(
            interaction.user.id,
            voice,
            rate,
            pitch,
            speaker_id,
        )

        voice_channel = interaction.user.voice.channel
        voice_client = interaction.guild.voice_client

        if voice_client is None:
            voice_client = await voice_channel.connect()
        elif voice_client.channel != voice_channel:
            await voice_client.move_to(voice_channel)

        if voice_client.is_playing():
            await interaction.response.send_message("我現在還在講話，請等一下再送。", ephemeral=True)
            return

        self.mark_used(interaction.guild.id)

        await interaction.response.defer()

        filename = f"tts_{uuid.uuid4()}.mp3"

        try:
            if speaker_id is not None:
                tts_text = f"{speaker_id}說：{text}"
            else:
                tts_text = text

            communicate = edge_tts.Communicate(
                text=tts_text,
                voice=voice_map[voice],
                rate=rate,
                pitch=pitch,
            )

            await communicate.save(filename)

            source = discord.FFmpegPCMAudio(filename)
            voice_client.play(source)

            while voice_client.is_playing():
                await asyncio.sleep(0.5)

            await interaction.followup.send(f"已播放：{tts_text}")

        finally:
            if os.path.exists(filename):
                os.remove(filename)


async def setup(bot):
    await bot.add_cog(TTS(bot))