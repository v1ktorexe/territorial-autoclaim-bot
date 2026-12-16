import discord
from discord.ext import commands
from discord import app_commands
from datetime import datetime, timezone
import re

class PointsTransfer(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
    
    @app_commands.command(name="points_transfer", description="Transfer points from old bot leaderboard")
    @app_commands.describe(message_id="Message ID of the leaderboard to transfer")
    async def points_transfer(self, interaction: discord.Interaction, message_id: str):
        try:
            if interaction.user.id != 780678948949721119:
                await interaction.response.send_message("❌ You are not authorized to use this command!", ephemeral=True)
                return
            
            if self.bot.db is None:
                await interaction.response.send_message("❌ Database not available!", ephemeral=True)
                return
            
            if not interaction.guild:
                await interaction.response.send_message("❌ This command can only be used in servers!", ephemeral=True)
                return
            
            await interaction.response.defer()
            
            try:
                message = await interaction.channel.fetch_message(int(message_id))
            except:
                await interaction.followup.send("❌ Message not found!")
                return
            
            content = message.content
            if not content and message.embeds:
                content = message.embeds[0].description or ""
            
            if not content:
                await interaction.followup.send("❌ No content found in message!")
                return
            
            print(f"[POINTS_TRANSFER] Processing message content: {content[:200]}...")
            
            pattern = r'(?:@([^•]+)|<@(\d+)>)\s*•\s*([\d,]+\.?\d*)'
            matches = re.findall(pattern, content)
            
            if not matches:
                await interaction.followup.send("❌ No valid entries found in leaderboard!")
                return
            
            transferred_count = 0
            total_points = 0
            failed_transfers = []
            
            for match in matches:
                username, user_id, points_str = match
                
                try:
                    # Replace . with empty string (it represents thousands separator)
                    # Then replace , with empty string if any
                    points = float(points_str.replace('.', '').replace(',', ''))
                except:
                    continue
                
                if user_id:
                    target_user_id = int(user_id)
                    print(f"[POINTS_TRANSFER] Processing user ID: {target_user_id}, Points: {points}")
                else:
                    print(f"[POINTS_TRANSFER] Skipping username entry: {username.strip()}")
                    continue
                
                user_cult_data = None
                try:
                    user_cult_data = await self.bot.db.cults.find_one({
                        "guild_id": interaction.guild.id,
                        "members": target_user_id,
                        "active": True
                    })
                except:
                    pass
                
                try:
                    await self.bot.db.points.insert_one({
                        "user_id": target_user_id,
                        "user_name": f"<@{target_user_id}>",
                        "guild_id": interaction.guild.id,
                        "guild_name": interaction.guild.name,
                        "amount": points,
                        "base_amount": points,
                        "multiplier_used": 1.0,
                        "cult_id": str(user_cult_data["_id"]) if user_cult_data else None,
                        "cult_name": user_cult_data["cult_name"] if user_cult_data else None,
                        "type": "transfer",
                        "transferred_by": interaction.user.id,
                        "source_message_id": message_id,
                        "timestamp": datetime.now(timezone.utc)
                    })
                    
                    transferred_count += 1
                    total_points += points
                    print(f"[POINTS_TRANSFER] Successfully transferred {points} points to {target_user_id}")
                    
                except Exception as e:
                    print(f"[POINTS_TRANSFER] Failed to save transaction for {target_user_id}: {e}")
                    failed_transfers.append(f"<@{target_user_id}> (save failed)")
            
            embed = discord.Embed(
                title="✅ Points Transfer Complete",
                color=0x00ff00
            )
            embed.add_field(
                name="Summary",
                value=f"**Transferred:** {transferred_count} users\n**Total Points:** {total_points:,.0f}\n**Failed:** {len(failed_transfers)}",
                inline=False
            )
            
            if failed_transfers:
                embed.add_field(
                    name="Failed Transfers",
                    value="\n".join(failed_transfers[:10]) + ("..." if len(failed_transfers) > 10 else ""),
                    inline=False
                )
            
            embed.set_footer(text=f"Source Message ID: {message_id}")
            
            await interaction.followup.send(embed=embed)
            
            print(f"[POINTS_TRANSFER] Transfer complete: {transferred_count} successful, {len(failed_transfers)} failed")
            
        except Exception as e:
            print(f"[POINTS_TRANSFER] Error in points_transfer command: {e}")
            try:
                await interaction.followup.send("❌ An error occurred during transfer!")
            except:
                pass

async def setup(bot):
    await bot.add_cog(PointsTransfer(bot))