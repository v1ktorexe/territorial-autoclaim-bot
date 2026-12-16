import discord
from discord.ext import commands
from discord import app_commands
from datetime import datetime, timezone
import aiohttp
import re
import logging
from utils.components import get_embed_style

logger = logging.getLogger("TerritorialBot")

class TestWinlog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
    
    @app_commands.command(name="test_winlog", description="Display the latest win log for your clan (TEST MODE - no actual credits)")
    async def test_winlog(self, interaction: discord.Interaction):
        try:
            # Permission check
            if interaction.user.id != 780678948949721119:
                if not interaction.guild.owner or interaction.user.id != interaction.guild.owner.id:
                    await interaction.response.send_message("❌ Only server owner or authorized user can use this command!", ephemeral=True)
                    return
            
            await interaction.response.defer(ephemeral=False)
            
            if self.bot.db is None:
                await interaction.followup.send("❌ Database not available!", ephemeral=True)
                return
            
            # Check winlog settings
            settings = await self.bot.db.winlog_settings.find_one({"guild_id": interaction.guild.id, "active": True})
            
            if not settings:
                await interaction.followup.send("❌ No active winlog settings found for this server!\nUse `/set_winlog` to configure.", ephemeral=True)
                return
            
            clan_filter = settings.get("clan_name", "").strip()
            
            if not clan_filter:
                await interaction.followup.send("❌ No clan filter configured!\nUse `/set_winlog` to set a clan name.", ephemeral=True)
                return
            
            # Fetch from territorial.io
            try:
                timeout = aiohttp.ClientTimeout(total=10)
                async with aiohttp.ClientSession(timeout=timeout) as session:
                    async with session.get('https://territorial.io/clan-results', headers={'User-Agent': 'Mozilla/5.0'}) as response:
                        if response.status != 200:
                            await interaction.followup.send(f"❌ Failed to fetch from territorial.io (HTTP {response.status})", ephemeral=True)
                            return
                        
                        content = await response.text()
            except Exception as e:
                await interaction.followup.send(f"❌ Error fetching data: {str(e)}", ephemeral=True)
                return
            
            # Parse the content
            lines = [line.strip() for line in content.strip().split('\n') if line.strip()]
            
            if len(lines) < 8:
                await interaction.followup.send("❌ Not enough data from territorial.io", ephemeral=True)
                return
            
            # Find Time: entries
            time_indices = [i for i, line in enumerate(lines) if line.startswith('Time:')]
            
            if not time_indices:
                await interaction.followup.send("❌ No win logs found on territorial.io", ephemeral=True)
                return
            
            # Try to find the latest log matching the clan filter (case-insensitive)
            latest_match = None
            
            for start_idx in time_indices:
                if start_idx + 10 >= len(lines):
                    continue
                
                winning_clan_line = lines[start_idx + 4]
                clan_match = re.search(r'Winning Clan:\s*\[([^\]]+)\]', winning_clan_line)
                
                if clan_match:
                    winning_clan = clan_match.group(1).strip()
                    if winning_clan.lower() == clan_filter.lower():
                        latest_match = start_idx
                        break
            
            if latest_match is None:
                await interaction.followup.send(f"❌ No recent win logs found for clan **{clan_filter}**\nCheck territorial.io/clan-results to verify.", ephemeral=True)
                return
            
            # Parse the win log data
            start_idx = latest_match
            time_line = lines[start_idx]
            contest_line = lines[start_idx + 1]
            map_line = lines[start_idx + 2]
            player_count_line = lines[start_idx + 3]
            winning_clan_line = lines[start_idx + 4]
            prev_points_line = lines[start_idx + 5]
            gain_line = lines[start_idx + 6]
            curr_points_line = lines[start_idx + 7]
            
            # Extract data
            win_time = re.search(r'Time:\s*(.+)', time_line).group(1).strip()
            is_contest = 'yes' in contest_line.lower() or 'true' in contest_line.lower()
            map_name = re.search(r'Map:\s*(.+)', map_line).group(1).strip()
            player_count = int(re.search(r'Player Count:\s*(\d+)', player_count_line).group(1))
            winning_clan = re.search(r'Winning Clan:\s*\[([^\]]+)\]', winning_clan_line).group(1).strip()
            prev_points = re.search(r'Prev\.?\s*Points\s*:\s*([\d.]+)', prev_points_line).group(1)
            curr_points = re.search(r'Curr\.?\s*Points\s*:\s*([\d.]+)', curr_points_line).group(1)
            
            base_points = player_count
            points = base_points * 2 if is_contest else base_points
            
            # Find payout accounts and clan winners
            payout_accounts = []
            clan_winners = []
            
            for i in range(start_idx + 8, min(len(lines), start_idx + 20)):
                current_line = lines[i]
                
                if current_line.startswith('Time:'):
                    break
                
                if 'Payout' in current_line or 'payout' in current_line.lower():
                    payout_text = current_line.split(':', 1)[1].strip() if ':' in current_line else current_line.replace('Payout', '').strip()
                    method1 = re.findall(r'([^\s,]{1,5})\s+[\d.]+', payout_text)
                    payout_accounts = list(dict.fromkeys([acc for acc in method1 if 1 <= len(acc) <= 5]))
                
                if 'Clan Winners' in current_line or 'clan winners' in current_line.lower():
                    winners_text = current_line.split(':', 1)[1].strip() if ':' in current_line else current_line.replace('Clan Winners', '').strip()
                    winners_text = re.sub(r'\(\d+ more\.\.\.\)$', '', winners_text).strip()
                    if winners_text:
                        parts = winners_text.split(',')
                        seen = set()
                        for part in parts:
                            acc = part.strip()
                            if 1 <= len(acc) <= 5 and acc not in seen:
                                clan_winners.append(acc)
                                seen.add(acc)
            
            # Create unique test log ID
            log_id = f"TEST_{win_time}_{winning_clan}_{player_count}_{map_name}"
            
            # Get server multiplier
            multiplier_data = await self.bot.db.multipliers.find_one({"guild_id": interaction.guild.id, "active": True})
            server_multiplier = float(multiplier_data["multiplier"]) if multiplier_data else 1.0
            
            # Import the test view classes
            from utils.winlog import TestWinLogClaimView, TestLegacyWinLogClaimView
            
            # Determine which style to use
            style = await get_embed_style(self.bot, interaction.guild.id, kind="winlog")
            view_type = TestLegacyWinLogClaimView if style == "old" else TestWinLogClaimView
            
            # Create the test view
            view = view_type(
                self.bot, guild_id=interaction.guild.id, log_id=log_id, points=points,
                server_multiplier=server_multiplier, clan_name=winning_clan,
                map_name=map_name, is_contest=is_contest, player_count=player_count,
                prev_points=prev_points, curr_points=curr_points,
            )
            
            # Get account links for auto-claim simulation
            account_links = await self.bot.db.account_links.find({"guild_id": interaction.guild.id}).to_list(None)
            await view.auto_claim(clan_winners, account_links)
            
            # Send the test view
            channel = interaction.channel
            message = await view.send(channel)
            
            # Close the deferred interaction
            await interaction.followup.send("? Test winlog displayed successfully!", ephemeral=True)
            
            logger.info(f"Test winlog sent by {interaction.user} in {interaction.guild.name}")
            
        except Exception as e:
            try:
                await interaction.followup.send(f"❌ Error creating test winlog: {str(e)}", ephemeral=True)
            except:
                pass
            logger.error(f"Error in test_winlog: {e}")
            import traceback
            traceback.print_exc()

async def setup(bot):
    await bot.add_cog(TestWinlog(bot))
