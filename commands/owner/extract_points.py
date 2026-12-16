import discord
from discord.ext import commands
from discord import app_commands
import re

class ExtractPoints(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
    
    @app_commands.command(name="extract_points", description="Extract user IDs and points from message")
    @app_commands.describe(message_id="Message ID to extract data from")
    async def extract_points(self, interaction: discord.Interaction, message_id: str):
        if interaction.user.id != 780678948949721119:
            await interaction.response.send_message("❌ You don't have permission to use this command!", ephemeral=True)
            return
        
        if not interaction.guild:
            await interaction.response.send_message("❌ This command can only be used in servers!", ephemeral=True)
            return
        
        try:
            message_id_int = int(message_id)
            message = await interaction.channel.fetch_message(message_id_int)
        except:
            await interaction.response.send_message("❌ Message not found in this channel!", ephemeral=True)
            return
        
        if not message.embeds or not message.embeds[0].description:
            await interaction.response.send_message("❌ No embed content found!", ephemeral=True)
            return
        
        # Extract all matches at once
        matches = re.findall(r'<@!?(\d+)>\s*•\s*([\d.,]+)', message.embeds[0].description)
        
        if not matches:
            await interaction.response.send_message("❌ No data found!", ephemeral=True)
            return
        
        # Get current count
        try:
            with open("extracted_points.txt", "r") as f:
                start_num = sum(1 for _ in f) + 1
        except FileNotFoundError:
            start_num = 1
        
        # Write all at once
        with open("extracted_points.txt", "a") as f:
            f.write(''.join(f"{start_num + i},{user_id},{number_str.replace(',', '').replace('.', '')}\n" 
                           for i, (user_id, number_str) in enumerate(matches)))
        
        await interaction.response.send_message(f"✅ Extracted {len(matches)} entries", ephemeral=True)

async def setup(bot):
    await bot.add_cog(ExtractPoints(bot))
