import os
import uuid
import asyncio
import discord
from discord.ext import commands
from discord import app_commands
import edge_tts
import json


class TTS(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.settings_file = "tts_settings.json"
        self.user_settings = self.load_settings()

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
        }

        return self.user_settings.get(user_id, default_setting)

    def update_user_setting(self, user_id, voice, rate, pitch):
        user_id = str(user_id)

        self.user_settings[user_id] = {
            "voice": voice,
            "rate": rate,
            "pitch": pitch,
        }

        self.save_settings()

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

        await interaction.response.send_message(f"已加入語音頻道：{voice_channel.name}")

    @app_commands.command(name="leave", description="讓機器人離開語音頻道")
    async def leave(self, interaction: discord.Interaction):
        voice_client = interaction.guild.voice_client

        if voice_client is None:
            await interaction.response.send_message("我目前沒有在語音頻道裡。", ephemeral=True)
            return

        await voice_client.disconnect()
        await interaction.response.send_message("已離開語音頻道。")

    @app_commands.command(name="say", description="把文字轉成語音並在語音頻道播放")
    @app_commands.describe(
        text="要讓機器人唸出的文字",
        voice="聲音，female 或 male",
        rate="語速，例如 +20%、-10%、+0%",
        pitch="音高，例如 +10Hz、-5Hz、+0Hz"
    )
    async def say(
        self,
        interaction: discord.Interaction,
        text: str,
        voice: str | None = None,
        rate: str | None = None,
        pitch: str | None = None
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

        if voice not in voice_map:
            await interaction.response.send_message("voice 只能填 female 或 male。", ephemeral=True)
            return

        self.update_user_setting(interaction.user.id, voice, rate, pitch)

        voice_channel = interaction.user.voice.channel
        voice_client = interaction.guild.voice_client

        if voice_client is None:
            voice_client = await voice_channel.connect()
        elif voice_client.channel != voice_channel:
            await voice_client.move_to(voice_channel)

        if voice_client.is_playing():
            await interaction.response.send_message("我現在還在講話，請等一下再送。", ephemeral=True)
            return

        await interaction.response.defer()

        filename = f"tts_{uuid.uuid4()}.mp3"

        try:
            communicate = edge_tts.Communicate(
                text=text,
                voice=voice_map[voice],
                rate=rate,
                pitch=pitch,
            )

            await communicate.save(filename)

            source = discord.FFmpegPCMAudio(filename)
            voice_client.play(source)

            while voice_client.is_playing():
                await asyncio.sleep(0.5)

            await interaction.followup.send(f"已播放：{text}")

        finally:
            if os.path.exists(filename):
                os.remove(filename)


async def setup(bot):
    await bot.add_cog(TTS(bot))