from discord.ext import commands
import discord
from discord import app_commands
import logging

logger = logging.getLogger('DiscordBot.Chat')
OWNER_ID = 780678948949721119

class ChatCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        # Initialize chat_allowed_users set in bot if it doesn't exist
        if not hasattr(self.bot, 'chat_allowed_users'):
            self.bot.chat_allowed_users = set()
    
    @app_commands.command(name="chat", description="Send anonymous message")
    @app_commands.describe(
        message="Message to send",
        channel="Channel to send in (optional, defaults to current)"
    )
    async def chat(self, interaction: discord.Interaction, message: str, channel: discord.TextChannel = None):
        # Check if user is owner or in allowed list
        if interaction.user.id != OWNER_ID and interaction.user.id not in self.bot.chat_allowed_users:
            await interaction.response.send_message("❌ You don't have permission to use this command.", ephemeral=True)
            return
        
        target_channel = channel or interaction.channel
        
        try:
            await target_channel.send(message)
            await interaction.response.send_message(f"✅ Sent to {target_channel.mention}", ephemeral=True)
            logger.info(f'User {interaction.user.id} sent anonymous message to channel {target_channel.id}')
        except Exception as e:
            logger.error(f'Error in chat command: {e}')
            await interaction.response.send_message("❌ Failed to send message.", ephemeral=True)

async def setup(bot):
    await bot.add_cog(ChatCog(bot))
