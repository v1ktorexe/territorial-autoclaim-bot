import discord
from discord.ext import commands
from discord import app_commands
from datetime import datetime, timezone
import random

class Coinflip(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
    
    @app_commands.command(name="coinflip", description="Flip a coin")
    async def coinflip(self, interaction: discord.Interaction):
        try:
            if self.bot.db is None:
                await interaction.response.send_message("❌ Database not available!", ephemeral=True)
                return
            if not interaction.guild:
                await interaction.response.send_message("❌ This command can only be used in servers!", ephemeral=True)
                return
            result = random.choice(["Heads", "Tails"])            
            await self.bot.db.coinflip_history.insert_one({
                "user_id": interaction.user.id,
                "user_name": str(interaction.user),
                "guild_id": interaction.guild.id,
                "guild_name": interaction.guild.name,
                "result": result,
                "timestamp": datetime.now(timezone.utc)
            })
            emoji = "🪙" if result == "Heads" else "🔘"
            color = 0xffd700 if result == "Heads" else 0xc0c0c0
            embed = discord.Embed(
                description=f"{emoji} **{result}**",
                color=color
            )
            await interaction.response.send_message(embed=embed)            
        except Exception as e:
            try:
                await interaction.response.send_message("❌ An error occurred!", ephemeral=True)
            except:
                await interaction.followup.send("❌ An error occurred!", ephemeral=True)
            print(f"Error in coinflip command: {e}")

async def setup(bot):
    await bot.add_cog(Coinflip(bot))
