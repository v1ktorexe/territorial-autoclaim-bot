import discord
from discord.ext import commands
import asyncio
import logging
import os
from pathlib import Path
from motor.motor_asyncio import AsyncIOMotorClient
from dotenv import load_dotenv
from aiohttp import web
import aiohttp
import re
from datetime import datetime, timezone
from utils.winlog import LegacyWinLogClaimView, WinLogClaimView
from utils.components import get_embed_style

# 
# Load environment variables
load_dotenv()

# Configure logging 
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s | %(levelname)s | %(name)s | %(message)s',
    handlers=[
        logging.FileHandler('bot.log', encoding='utf-8'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger('TerritorialBot')

class TerritorialBot(commands.Bot):
    def __init__(self):
        intents = discord.Intents.default()
        intents.message_content = True
        intents.guilds = True
        intents.members = True
        
        super().__init__(
            command_prefix='!',
            intents=intents,
            help_command=None
        )
        
        self.mongodb_client = None
        self.db = None
        self.join_channel_id = 1391460533982462023
        self.leave_channel_id = 1391460563401576659
        self.log_channel_id = 1391463375304921108
        self.reward_monitor = None
        self.processed_rewards = set()
        self.last_log_time = 0
        self.winlog_claims = {}
        self.processed_winlogs = set()
        self.winlog_monitor = None
        self.last_winlog_time = None
        self.processed_log_ids = set()
        self.winlog_persistence_file = "processed_winlogs.txt"
        self.chat_allowed_users = set()  # Track users allowed to use /chat command
        
    async def setup_hook(self):
        """Called when the bot is starting up"""
        logger.info("Setting up bot...")
        
        # Connect to MongoDB
        await self.connect_mongodb()
        
        # Load all commands from subfolders
        await self.load_commands()
        
        # Sync slash commands
        try:
            synced = await self.tree.sync()
            logger.info(f"Synced {len(synced)} slash commands")
            
            # Force sync for current guild if in development
            if len(self.guilds) == 1:
                guild = self.guilds[0]
                synced_guild = await self.tree.sync(guild=guild)
                logger.info(f"Force synced {len(synced_guild)} commands for guild {guild.name}")
                
        except Exception as e:
            logger.error(f"Failed to sync commands: {e}")
    
    async def connect_mongodb(self):
        """Connect to MongoDB"""
        try:
            mongodb_uri = os.getenv('MONGODB_URI')
            if not mongodb_uri:
                logger.error("MONGODB_URI not found in environment variables")
                return

            mongodb_database = os.getenv('MONGODB_DATABASE', '').strip()
            if not mongodb_database:
                logger.error("MONGODB_DATABASE not found in environment variables")
                return

            self.mongodb_client = AsyncIOMotorClient(mongodb_uri)
            self.db = self.mongodb_client[mongodb_database]
            
            # Test connection
            await self.mongodb_client.admin.command('ping')
            logger.info("Successfully connected to MongoDB")
            
            # Create unique index on processed_winlogs to prevent duplicates
            await self.db.processed_winlogs.create_index(
                [("clan_name", 1), ("log_id", 1)],
                unique=True
            )
            logger.info("Ensured unique index on processed_winlogs")
            
        except Exception as e:
            logger.error(f"Failed to connect to MongoDB: {e}")
    
    async def load_commands(self):
        """Load all commands from commands folder and subfolders"""
        commands_path = Path("commands")
        
        if not commands_path.exists():
            logger.warning("Commands folder not found, creating it...")
            commands_path.mkdir(exist_ok=True)
            return
        
        loaded_count = 0
        failed_count = 0
        total_files = sum(1 for f in commands_path.rglob("*.py") if not f.name.startswith("__"))
        
        # Walk through all Python files in commands folder and subfolders
        for py_file in commands_path.rglob("*.py"):
            if py_file.name.startswith("__"):
                continue
                
            # Convert path to module format
            module_path = str(py_file.with_suffix("")).replace(os.sep, ".")
            cmd_name = py_file.stem
            
            try:
                await self.load_extension(module_path)
                loaded_count += 1
                print(f"/{cmd_name} - loaded")
            except Exception as e:
                failed_count += 1
                logger.error(f"Failed to load /{cmd_name}: {e}")
        
        print(f"\nTotal commands: {loaded_count}/{total_files} loaded")
    
    async def on_ready(self):
        """Called when bot is ready"""
        logger.info(f"Bot logged in as {self.user} (ID: {self.user.id})")
        logger.info(f"Connected to {len(self.guilds)} guilds")
        
        # Set bot status
        activity = discord.CustomActivity(name='Made by v1ktor')
        await self.change_presence(activity=activity)
        logger.info("Bot status set to 'Made by v1ktor'")
        
        # Send startup log
        log_channel = self.get_channel(self.log_channel_id)
        if log_channel:
            embed = discord.Embed(
                title="🟢 Bot Started",
                color=0x00ff00,
                timestamp=discord.utils.utcnow()
            )
            embed.add_field(name="Status", value="Online", inline=True)
            embed.add_field(name="Guilds", value=str(len(self.guilds)), inline=True)
            embed.add_field(name="Commands", value=str(len(self.tree.get_commands())), inline=True)
            await log_channel.send(embed=embed)
        
        # Start reward monitoring
        self.start_reward_monitoring()
        
        # Start win log monitoring
        self.start_winlog_monitoring()
        
        # Start war monitoring
        self.start_war_monitoring()
    
    async def on_message(self, message):
        """Handle DM messages from bot owner"""
        # Ignore messages from the bot itself
        if message.author.id == self.user.id:
            return
        
        # Only process DMs from the owner
        if message.guild is None and message.author.id == 780678948949721119:
            content = message.content.strip()
            
            # Check if message starts with "chat "
            if content.lower().startswith("chat "):
                # Extract user ID
                try:
                    user_id_str = content[5:].strip()
                    user_id = int(user_id_str)
                    
                    # Toggle user access
                    if user_id in self.chat_allowed_users:
                        self.chat_allowed_users.remove(user_id)
                        await message.channel.send(f"✅ Removed chat access for user ID: {user_id}")
                        logger.info(f"Owner removed chat access for user {user_id}")
                    else:
                        self.chat_allowed_users.add(user_id)
                        await message.channel.send(f"✅ Granted chat access to user ID: {user_id}")
                        logger.info(f"Owner granted chat access to user {user_id}")
                    
                    # Try to notify the user
                    try:
                        user = await self.fetch_user(user_id)
                        if user_id in self.chat_allowed_users:
                            await user.send("✅ You have been granted access to the `/chat` command by the bot owner.")
                        else:
                            await user.send("❌ Your access to the `/chat` command has been revoked by the bot owner.")
                    except:
                        await message.channel.send("⚠️ Could not send DM to user (they may have DMs disabled)")
                    
                except ValueError:
                    await message.channel.send("❌ Invalid user ID. Usage: `chat <user_id>`")
                except Exception as e:
                    await message.channel.send(f"❌ Error: {e}")
                    logger.error(f"Error toggling chat access: {e}")
            
            elif content.lower() == "chat":
                # Show current allowed users
                if self.chat_allowed_users:
                    users_list = ", ".join(str(uid) for uid in self.chat_allowed_users)
                    await message.channel.send(f"**Users with chat access:**\n{users_list}")
                else:
                    await message.channel.send("**No users currently have chat access**\n\nUsage: `chat <user_id>` to toggle access")
        
        # Process commands normally
        await self.process_commands(message)

    
    async def on_guild_join(self, guild):
        """Called when bot joins a guild"""
        try:
            # Get the user who added the bot
            async for entry in guild.audit_logs(action=discord.AuditLogAction.bot_add, limit=1):
                if entry.target.id == self.user.id:
                    inviter = entry.user
                    break
            else:
                inviter = None
            
            # Send notification to join channel
            channel = self.get_channel(self.join_channel_id)
            if channel:
                embed = discord.Embed(
                    title="🎉 Bot Added to New Server",
                    color=0x00ff00,
                    timestamp=discord.utils.utcnow()
                )
                embed.add_field(name="Server", value=f"{guild.name} (ID: {guild.id})", inline=False)
                embed.add_field(name="Members", value=str(guild.member_count), inline=True)
                embed.add_field(name="Owner", value=str(guild.owner), inline=True)
                
                if inviter:
                    embed.add_field(name="Added by", value=f"{inviter} (ID: {inviter.id})", inline=False)
                
                embed.set_thumbnail(url=guild.icon.url if guild.icon else None)
                
                await channel.send(embed=embed)
            
            # Log to database
            if self.db:
                await self.db.guild_events.insert_one({
                    "event": "join",
                    "guild_id": guild.id,
                    "guild_name": guild.name,
                    "member_count": guild.member_count,
                    "inviter_id": inviter.id if inviter else None,
                    "inviter_name": str(inviter) if inviter else None,
                    "timestamp": datetime.now(timezone.utc)
                })
            
            logger.info(f"Joined guild: {guild.name} (ID: {guild.id}) - Added by: {inviter}")
            
        except Exception as e:
            logger.error(f"Error handling guild join: {e}")
    
    async def on_guild_remove(self, guild):
        """Called when bot leaves a guild"""
        try:
            # Send notification to leave channel
            channel = self.get_channel(self.leave_channel_id)
            if channel:
                embed = discord.Embed(
                    title="❌ Bot Removed from Server",
                    color=0xff0000,
                    timestamp=discord.utils.utcnow()
                )
                embed.add_field(name="Server", value=f"{guild.name} (ID: {guild.id})", inline=False)
                embed.add_field(name="Members", value=str(guild.member_count), inline=True)
                embed.add_field(name="Owner", value=str(guild.owner), inline=True)
                
                embed.set_thumbnail(url=guild.icon.url if guild.icon else None)
                
                await channel.send(embed=embed)
            
            # Log to database
            if self.db:
                await self.db.guild_events.insert_one({
                    "event": "leave",
                    "guild_id": guild.id,
                    "guild_name": guild.name,
                    "member_count": guild.member_count,
                    "timestamp": datetime.now(timezone.utc)
                })
            
            logger.info(f"Left guild: {guild.name} (ID: {guild.id})")
            
        except Exception as e:
            logger.error(f"Error handling guild leave: {e}")
    
    async def on_command_error(self, ctx, error):
        """Global error handler"""
        logger.error(f"Command error in {ctx.command}: {error}")
    
    def start_reward_monitoring(self):
        """Start reward monitoring task"""
        if self.reward_monitor is None or self.reward_monitor.done():
            self.reward_monitor = asyncio.create_task(self.monitor_rewards())
            logger.info("Started reward monitoring")
    
    async def monitor_rewards(self):
        """Monitor rewards every 3 seconds"""
        import time
        while True:
            try:
                if self.db is None:
                    await asyncio.sleep(3)
                    continue
                
                current_time = time.time()
                
                # Get all active reward settings sorted by amount (highest first)
                rewards = await self.db.reward_roles.find({"active": True}).sort("amount", -1).to_list(None)
                
                # Log every 5 seconds to Discord
                if current_time - self.last_log_time >= 5:
                    log_channel = self.get_channel(1392150722698809374)
                    if log_channel and len(rewards) > 0:
                        embed = discord.Embed(
                            description=f"Reward monitor: {len(self.processed_rewards)} processed, {len(rewards)} active settings",
                            color=0x2b2d31
                        )
                        await log_channel.send(embed=embed)
                    self.last_log_time = current_time
                
                # Group rewards by guild and type to find highest eligible roles
                guild_rewards = {}
                for reward in rewards:
                    guild_id = reward["guild_id"]
                    reward_type = reward["type"]
                    if guild_id not in guild_rewards:
                        guild_rewards[guild_id] = {"points": [], "wins": []}
                    guild_rewards[guild_id][reward_type].append(reward)
                
                for guild_id, types in guild_rewards.items():
                    guild = self.get_guild(guild_id)
                    if not guild:
                        continue
                    
                    for reward_type, type_rewards in types.items():
                        if not type_rewards:
                            continue
                        
                        # Get all users' totals for this type in this guild
                        collection = self.db.points if reward_type == "points" else self.db.wins
                        pipeline = [
                            {"$match": {"guild_id": guild_id}},
                            {"$group": {"_id": "$user_id", "total": {"$sum": "$amount"}}}
                        ]
                        users = await collection.aggregate(pipeline).to_list(None)
                        
                        for user_data in users:
                            user_id = user_data["_id"]
                            total = user_data["total"]
                            
                            # Find highest eligible reward for this user
                            highest_reward = None
                            for reward in type_rewards:
                                if total >= reward["amount"]:
                                    if not highest_reward or reward["amount"] > highest_reward["amount"]:
                                        highest_reward = reward
                            
                            if not highest_reward:
                                continue
                            
                            reward = highest_reward
                            channel = guild.get_channel(reward["channel_id"])
                            role = guild.get_role(reward["role_id"])
                            
                            if not channel or not role:
                                continue
                            # Check if user is actually in THIS guild
                            member = guild.get_member(user_id)
                            if not member:
                                try:
                                    member = await guild.fetch_member(user_id)
                                except:
                                    continue
                            
                            # Create unique key
                            key = f"{reward['_id']}_{user_id}"
                            
                            if key in self.processed_rewards:
                                continue
                            
                            # Check if user already has this exact role
                            if role in member.roles:
                                self.processed_rewards.add(key)
                                continue
                            
                            # Give milestone role (keep all previous roles)
                            try:
                                # Give new role
                                await member.add_roles(role, reason=f"Milestone: {total:,.0f} {reward['type']}")
                                self.processed_rewards.add(key)
                                
                                # Send milestone notification
                                embed = discord.Embed(
                                    description=f"Congratulations {member.mention}, you have reached {total:,.0f} {reward['type']} and you are rewarded with {role.mention}",
                                    color=0x00ff00
                                )
                                await channel.send(embed=embed)
                                
                                # Send log to specific channel
                                log_channel = self.get_channel(1392150722698809374)
                                if log_channel:
                                    log_embed = discord.Embed(
                                        description=f"Gave {role.name} to {member.display_name} for {total:,} {reward['type']} in {guild.name}",
                                        color=0x00ff00
                                    )
                                    await log_channel.send(embed=log_embed)
                                
                            except discord.Forbidden:
                                log_channel = self.get_channel(1392150722698809374)
                                if log_channel:
                                    embed = discord.Embed(
                                        description=f"No permission to give {role.name} to {member.display_name} in {guild.name}",
                                        color=0xff0000
                                    )
                                    await log_channel.send(embed=embed)
                    
                            except Exception as e:
                                log_channel = self.get_channel(1392150722698809374)
                                if log_channel:
                                    embed = discord.Embed(
                                        description=f"Failed to give {role.name} to {member.display_name}: {str(e)}",
                                        color=0xff0000
                                    )
                                    await log_channel.send(embed=embed)
                
                await asyncio.sleep(3)
                
            except Exception as e:
                logger.error(f"Error in reward monitoring: {e}")
                await asyncio.sleep(3)
    
    async def trigger_reward_check(self, user_id, guild_id):
        """Trigger immediate reward check for a user"""
        # Reward system runs automatically every 3 seconds
        pass
    
    async def scrape_territorial_winlogs(self):
        """Scrape territorial.io for new win logs with comprehensive detection"""
        try:
            # Skip if no guilds have winlog configured
            if self.db is None:
                return
            
            settings_count = await self.db.winlog_settings.count_documents({"active": True})
            if settings_count == 0:
                return
            
            timeout = aiohttp.ClientTimeout(total=10)
            async with aiohttp.ClientSession(timeout=timeout) as session:
                async with session.get('https://territorial.io/clan-results', headers={'User-Agent': 'Mozilla/5.0'}) as response:
                    if response.status != 200:
                        logger.error(f"HTTP {response.status} from territorial.io")
                        return
                    
                    content = await response.text()
                    logger.info(f"✓ Fetched {len(content)} characters from territorial.io")
                    
                    # Split and clean lines
                    all_lines = content.strip().split('\n')
                    lines = [line.strip() for line in all_lines if line.strip()]
                    logger.info(f"Found {len(lines)} non-empty lines")
                    
                    if len(lines) < 8:
                        logger.warning(f"Not enough lines: {len(lines)}")
                        return
                    
                    # Find ALL Time: entries
                    time_indices = []
                    for i, line in enumerate(lines):
                        if line.startswith('Time:'):
                            time_indices.append(i)
                    
                    logger.info(f"Found {len(time_indices)} Time entries at indices: {time_indices}")
                    
                    if not time_indices:
                        logger.warning("No Time: entries found")
                        return
                    
                    # Process ALL entries to ensure we don't miss any
                    logger.info(f"Processing {len(time_indices)} win entries")
                    
                    for entry_num, start_idx in enumerate(time_indices):
                        logger.info(f"\n=== Processing entry {entry_num + 1}/{len(time_indices)} at line {start_idx} ===")
                        
                        # Ensure we have enough lines for a complete entry
                        if start_idx + 10 >= len(lines):
                            logger.warning(f"Not enough lines after start_idx {start_idx}, skipping entry")
                            continue
                        
                        time_line = lines[start_idx]
                        contest_line = lines[start_idx + 1]
                        map_line = lines[start_idx + 2]
                        player_count_line = lines[start_idx + 3]
                        winning_clan_line = lines[start_idx + 4]
                        prev_points_line = lines[start_idx + 5]
                        gain_line = lines[start_idx + 6]
                        curr_points_line = lines[start_idx + 7]
                        
                        # Find payout line and extract account names - FORCED EXTRACTION
                        payout_accounts = []
                        logger.info(f"\n=== PAYOUT EXTRACTION START ===")
                        logger.info(f"Looking for payout line in lines {start_idx + 8} to {start_idx + 15}")
                        
                        for i in range(start_idx + 8, min(len(lines), start_idx + 15)):
                            current_line = lines[i]
                            logger.info(f"Line {i}: '{current_line}'")
                            
                            if 'Payout' in current_line or 'payout' in current_line.lower():
                                logger.info(f"\n*** FOUND PAYOUT LINE ***: {current_line}")
                                
                                # Extract everything after "Payout:"
                                payout_text = ""
                                if ':' in current_line:
                                    payout_text = current_line.split(':', 1)[1].strip()
                                else:
                                    payout_text = current_line.replace('Payout', '').replace('payout', '').strip()
                                
                                logger.info(f"Payout text extracted: '{payout_text}'")
                                
                                # METHOD 1: Find all sequences up to 5 chars followed by numbers
                                method1 = re.findall(r'([^\s,]{1,5})\s+[\d.]+', payout_text)
                                logger.info(f"Method 1 (account + number): {method1}")
                                
                                # METHOD 2: Split by comma and extract up to 5 chars
                                method2 = []
                                parts = payout_text.split(',')
                                for part in parts:
                                    part = part.strip()
                                    match = re.search(r'([^\s,]{1,5})', part)
                                    if match:
                                        method2.append(match.group(1))
                                logger.info(f"Method 2 (comma split): {method2}")
                                
                                # METHOD 3: Find ALL sequences up to 5 chars
                                method3 = re.findall(r'\b([^\s,]{1,5})\b', payout_text)
                                logger.info(f"Method 3 (all up to 5 char): {method3}")
                                
                                # METHOD 4: Manual parsing
                                method4 = []
                                words = payout_text.replace(',', ' ').split()
                                for word in words:
                                    if 1 <= len(word) <= 5:
                                        method4.append(word)
                                logger.info(f"Method 4 (word parsing): {method4}")
                                
                                # Combine and validate: max 5 chars
                                all_accounts = method1 + method2 + method3 + method4
                                seen = set()
                                for acc in all_accounts:
                                    if 1 <= len(acc) <= 5 and acc not in seen:
                                        payout_accounts.append(acc)
                                        seen.add(acc)
                                
                                logger.info(f"\n*** FINAL PAYOUT ACCOUNTS ***: {payout_accounts}")
                                logger.info(f"Total accounts found: {len(payout_accounts)}")
                                break
                        
                        if not payout_accounts:
                            logger.warning("\n!!! NO PAYOUT ACCOUNTS FOUND !!!")
                        
                        logger.info(f"=== PAYOUT EXTRACTION END ===\n")
                        
                        # Find Clan Winners line and extract account names
                        clan_winners = []
                        logger.info(f"\n=== CLAN WINNERS EXTRACTION START ===")
                        logger.info(f"Looking for Clan Winners line in lines {start_idx + 8} to {start_idx + 20}")
                        
                        for i in range(start_idx + 8, min(len(lines), start_idx + 20)):
                            current_line = lines[i]
                            
                            # Stop if we hit the next entry's Time: line
                            if current_line.startswith('Time:'):
                                break
                            
                            if 'Clan Winners' in current_line or 'clan winners' in current_line.lower():
                                logger.info(f"\n*** FOUND CLAN WINNERS LINE ***: {current_line}")
                                
                                # Extract everything after "Clan Winners:"
                                winners_text = ""
                                if ':' in current_line:
                                    winners_text = current_line.split(':', 1)[1].strip()
                                else:
                                    winners_text = current_line.replace('Clan Winners', '').replace('clan winners', '').strip()
                                
                                logger.info(f"Clan Winners text extracted: '{winners_text}'")
                                
                                # Remove trailing "(X more...)" if present
                                winners_text = re.sub(r'\(\d+ more\.\.\.\)$', '', winners_text).strip()
                                
                                # Parse comma-separated account names
                                if winners_text:
                                    parts = winners_text.split(',')
                                    seen = set()
                                    for part in parts:
                                        acc = part.strip()
                                        if 1 <= len(acc) <= 5 and acc not in seen:
                                            clan_winners.append(acc)
                                            seen.add(acc)
                                
                                logger.info(f"\n*** FINAL CLAN WINNERS ***: {clan_winners}")
                                logger.info(f"Total clan winners found: {len(clan_winners)}")
                                break
                        
                        if not clan_winners:
                            logger.warning("\n!!! NO CLAN WINNERS FOUND !!!")
                        
                        logger.info(f"=== CLAN WINNERS EXTRACTION END ===\n")
                        
                        # Extract and validate time with multiple patterns
                        time_patterns = [r'Time:\s*(.+)', r'Time:(.+)', r'Time\s*:\s*(.+)']
                        win_time = None
                        for pattern in time_patterns:
                            time_match = re.search(pattern, time_line)
                            if time_match:
                                win_time = time_match.group(1).strip()
                                break
                        
                        if not win_time:
                            logger.error(f"Could not parse time from: {time_line}")
                            continue
                        
                        logger.info(f"Parsed time: {win_time}")
                        
                        # Extract contest status with multiple patterns
                        contest_patterns = [r'Contest:\s*(\w+)', r'Contest:(.+)', r'Contest\s*:\s*(\w+)']
                        is_contest = False
                        for pattern in contest_patterns:
                            contest_match = re.search(pattern, contest_line)
                            if contest_match:
                                contest_value = contest_match.group(1).strip().lower()
                                is_contest = contest_value in ['yes', 'true', '1']
                                break
                        
                        logger.info(f"Contest status: {is_contest} from line: {contest_line}")
                        
                        # Extract map with multiple patterns
                        map_patterns = [r'Map:\s*(.+)', r'Map:(.+)', r'Map\s*:\s*(.+)']
                        map_name = 'Unknown'
                        for pattern in map_patterns:
                            map_match = re.search(pattern, map_line)
                            if map_match:
                                map_name = map_match.group(1).strip()
                                break
                        
                        logger.info(f"Map: {map_name}")
                        
                        # Extract player count with multiple patterns
                        count_patterns = [r'Player Count:\s*(\d+)', r'Player Count:(\d+)', r'Player\s*Count\s*:\s*(\d+)']
                        player_count = 0
                        for pattern in count_patterns:
                            player_count_match = re.search(pattern, player_count_line)
                            if player_count_match:
                                player_count = int(player_count_match.group(1))
                                break
                        
                        if player_count == 0:
                            logger.error(f"Could not parse player count from: {player_count_line}")
                            continue
                        
                        base_points = player_count
                        points = base_points * 2 if is_contest else base_points
                        logger.info(f"Player count: {player_count}, Base points: {base_points}, Final points: {points}, Contest: {is_contest}")
                        
                        # Extract winning clan with multiple patterns
                        clan_patterns = [r'Winning Clan:\s*\[([^\]]+)\]', r'Winning Clan:\s*\[(.+?)\]', r'Winning\s*Clan\s*:\s*\[([^\]]+)\]']
                        winning_clan = None
                        for pattern in clan_patterns:
                            clan_match = re.search(pattern, winning_clan_line)
                            if clan_match:
                                winning_clan = clan_match.group(1).strip()
                                break
                        
                        if not winning_clan:
                            logger.error(f"Could not parse winning clan from: {winning_clan_line}")
                            continue
                        
                        logger.info(f"Winning clan: {winning_clan}")
                        
                        # Create unique log ID after all fields are parsed
                        log_id = f"{win_time}_{winning_clan}_{player_count}_{map_name}"
                        logger.info(f"Log ID: {log_id}")
                        
                        # Check if already processed in database
                        existing_log = await self.db.processed_winlogs.find_one({
                            "clan_name": winning_clan,
                            "log_id": log_id
                        })
                        
                        if existing_log:
                            logger.info(f"Already processed: {log_id}")
                            continue
                        
                        # Save to database immediately (unique index prevents duplicates)
                        try:
                            await self.db.processed_winlogs.insert_one({
                                "clan_name": winning_clan,
                                "log_id": log_id,
                                "win_time": win_time,
                                "map_name": map_name,
                                "player_count": player_count,
                                "is_contest": is_contest,
                                "points": points,
                                "timestamp": datetime.now(timezone.utc)
                            })
                        except Exception as db_error:
                            if "duplicate" in str(db_error).lower():
                                logger.info(f"Duplicate prevented by database: {log_id}")
                                continue
                            else:
                                logger.error(f"Database error saving winlog: {db_error}")
                                continue
                        
                        logger.info(f"NEW LOG: {log_id}")
                        
                        # Extract prev points with multiple patterns
                        prev_patterns = [r'Prev\. Points:\s*([\d.]+)', r'Prev Points:\s*([\d.]+)', r'Prev\.?\s*Points\s*:\s*([\d.]+)']
                        prev_points = '0'
                        for pattern in prev_patterns:
                            prev_points_match = re.search(pattern, prev_points_line)
                            if prev_points_match:
                                prev_points = prev_points_match.group(1)
                                break
                        
                        # Extract curr points with multiple patterns
                        curr_patterns = [r'Curr\. Points:\s*([\d.]+)', r'Curr Points:\s*([\d.]+)', r'Curr\.?\s*Points\s*:\s*([\d.]+)']
                        curr_points = '0'
                        for pattern in curr_patterns:
                            curr_points_match = re.search(pattern, curr_points_line)
                            if curr_points_match:
                                curr_points = curr_points_match.group(1)
                                break
                        
                        logger.info(f"Points change: {prev_points} -> {curr_points}")
                        
                        # CRITICAL VALIDATION BEFORE PROCESSING
                        logger.info(f"\n{'='*80}")
                        logger.info(f"*** NEW WIN LOG DETECTED ***")
                        logger.info(f"{'='*80}")
                        logger.info(f"Time:          {win_time}")
                        logger.info(f"Winning Clan:  [{winning_clan}]")
                        logger.info(f"Map:           {map_name}")
                        logger.info(f"Player Count:  {player_count}")
                        logger.info(f"Contest:       {'YES' if is_contest else 'NO'}")
                        logger.info(f"Base Points:   {base_points}")
                        logger.info(f"Final Points:  {points} {'(x2 for contest)' if is_contest else ''}")
                        logger.info(f"Prev Points:   {prev_points}")
                        logger.info(f"Curr Points:   {curr_points}")
                        logger.info(f"Payout Accts:  {payout_accounts} ({len(payout_accounts)} accounts)")
                        logger.info(f"Clan Winners:  {clan_winners} ({len(clan_winners)} accounts)")
                        logger.info(f"Log ID:        {log_id}")
                        logger.info(f"{'='*80}\n")
                        
                        # Validate critical fields
                        if not winning_clan:
                            logger.error("CRITICAL ERROR: No winning clan found!")
                            continue
                        if player_count <= 0:
                            logger.error("CRITICAL ERROR: Invalid player count!")
                            continue
                        if points <= 0:
                            logger.error("CRITICAL ERROR: Invalid points!")
                            continue
                        
                        logger.info("All validations passed - proceeding to process\n")
                        
                        # Process for all configured guilds
                        await self.process_winlog_for_guilds(winning_clan, points, map_name, is_contest, player_count, prev_points, curr_points, log_id, clan_winners)
                        
                        logger.info(f"\n{'='*80}")
                        logger.info(f"*** WIN LOG PROCESSING COMPLETE ***")
                        logger.info(f"{'='*80}\n\n")
                    
        except asyncio.TimeoutError:
            logger.error("Timeout while scraping territorial.io")
        except aiohttp.ClientError as e:
            logger.error(f"Network error scraping territorial.io: {e}")
        except Exception as e:
            logger.error(f"Error scraping territorial.io: {e}")
            import traceback
            logger.error(f"Traceback: {traceback.format_exc()}")
    
    async def process_winlog_for_guilds(self, winning_clan, points, map_name, is_contest, player_count, prev_points, curr_points, log_id, clan_winners):
        """Process win log for all configured guilds"""
        try:
            if self.db is None:
                return
            
            # Get all active winlog settings
            settings = await self.db.winlog_settings.find({"active": True}).to_list(None)
            
            for setting in settings:
                guild = self.get_guild(setting["guild_id"])
                if not guild:
                    logger.warning(f"Guild {setting['guild_id']} not found, skipping")
                    continue
                
                clan_filter = setting.get("clan_name", "").strip()
                
                # CASE-INSENSITIVE MATCH
                clan_matches = (clan_filter.lower().strip() == winning_clan.lower().strip())
                
                logger.info(f"\n*** CLAN MATCHING ***")
                logger.info(f"Guild: {guild.name} (ID: {guild.id})")
                logger.info(f"Filter: '{clan_filter}' (normalized: '{clan_filter.lower().strip()}')")
                logger.info(f"Winning: '{winning_clan}' (normalized: '{winning_clan.lower().strip()}')")
                logger.info(f"Match Result: {clan_matches}")
                
                if not clan_matches:
                    logger.info(f"SKIPPED - Clan '{winning_clan}' does not match filter '{clan_filter}'\n")
                    continue
                
                logger.info(f"✓ MATCHED - Processing for guild {guild.name}\n")
                
                channel = guild.get_channel(setting["channel_id"])
                if not channel:
                    continue
                
                try:
                    # Freeze the event multiplier so every participant uses the
                    # same rate, including upgrades and unclaims made later.
                    multiplier_data = await self.db.multipliers.find_one({"guild_id": guild.id, "active": True})
                    server_multiplier = float(multiplier_data["multiplier"]) if multiplier_data else 1.0
                    style = await get_embed_style(self, guild.id, kind="winlog")
                    view_type = LegacyWinLogClaimView if style == "old" else WinLogClaimView
                    view = view_type(
                        self, guild_id=guild.id, log_id=log_id, points=points,
                        server_multiplier=server_multiplier, clan_name=winning_clan,
                        map_name=map_name, is_contest=is_contest, player_count=player_count,
                        prev_points=prev_points, curr_points=curr_points,
                    )
                    account_links = await self.db.account_links.find({"guild_id": guild.id}).to_list(None)
                    await view.auto_claim(clan_winners, account_links)
                    message = await view.send(channel)
                    logger.info("Clan victory %s sent to %s #%s (%s auto-claims)",
                                message.id, guild.name, channel.name, len(view.claimed_users))
                except Exception:
                    logger.exception("Failed to process clan victory for guild %s", guild.id)
                    
        except Exception as e:
            logger.error(f"Error processing winlog for guilds: {e}")
    
    def start_winlog_monitoring(self):
        """Start win log monitoring task"""
        if self.winlog_monitor is None or self.winlog_monitor.done():
            self.winlog_monitor = asyncio.create_task(self.monitor_winlogs())
            logger.info("Started territorial.io win log monitoring")
    
    async def monitor_winlogs(self):
        """Monitor territorial.io for new win logs every 10 seconds"""
        check_count = 0
        logger.info("Win log monitoring loop started")
        
        while True:
            try:
                await self.scrape_territorial_winlogs()
                check_count += 1
                
                # Log every 50 checks to confirm monitoring is active
                if check_count % 50 == 0:
                    total_logs = await self.db.processed_winlogs.count_documents({})
                    logger.info(f"Win log monitor: {check_count} checks completed, {total_logs} logs tracked")
                
                await asyncio.sleep(10)
            except Exception as e:
                logger.error(f"Error in winlog monitoring loop: {e}")
                import traceback
                logger.error(f"Traceback: {traceback.format_exc()}")
                await asyncio.sleep(10)
    
    def start_war_monitoring(self):
        """Start war monitoring task"""
        if not hasattr(self, 'war_monitor') or self.war_monitor is None or self.war_monitor.done():
            self.war_monitor = asyncio.create_task(self.monitor_wars())
            logger.info("Started war monitoring")
    
    async def monitor_wars(self):
        """Monitor active wars and end them when time expires"""
        while True:
            try:
                if self.db is None:
                    await asyncio.sleep(10)
                    continue
                
                # Get all active wars
                active_wars = await self.db.cult_wars.find({"active": True}).to_list(None)
                
                for war in active_wars:
                    end_time = war["end_time"]
                    if end_time.tzinfo is None:
                        end_time = end_time.replace(tzinfo=timezone.utc)
                    if datetime.now(timezone.utc) >= end_time:
                        await self.end_war_automatically(war)
                
                await asyncio.sleep(10)  # Check every 10 seconds
                
            except Exception as e:
                logger.error(f"Error in war monitoring: {e}")
                await asyncio.sleep(10)
    
    async def end_war_automatically(self, war):
        """Automatically end a war and determine winner"""
        try:
            guild = self.get_guild(war["guild_id"])
            if not guild:
                return
            
            # Get cult data
            from bson import ObjectId
            attacker_cult = await self.db.cults.find_one({"_id": ObjectId(war["attacker_cult_id"])})
            defender_cult = await self.db.cults.find_one({"_id": ObjectId(war["defender_cult_id"])})
            
            if not attacker_cult or not defender_cult:
                return
            
            # Calculate scores
            attacker_score = await self.calculate_war_score(attacker_cult, war)
            defender_score = await self.calculate_war_score(defender_cult, war)
            
            # Determine winner
            if attacker_score > defender_score:
                winner_cult = attacker_cult
                loser_cult = defender_cult
                winner_score = attacker_score
                loser_score = defender_score
            elif defender_score > attacker_score:
                winner_cult = defender_cult
                loser_cult = attacker_cult
                winner_score = defender_score
                loser_score = attacker_score
            else:
                winner_cult = None  # Tie
                winner_score = attacker_score
                loser_score = defender_score
            
            # Update war record
            await self.db.cult_wars.update_one(
                {"_id": war["_id"]},
                {
                    "$set": {
                        "active": False,
                        "ended_at": datetime.now(timezone.utc),
                        "attacker_score": attacker_score,
                        "defender_score": defender_score,
                        "winner_cult_id": str(winner_cult["_id"]) if winner_cult else None,
                        "auto_ended": True
                    }
                }
            )
            
            # Create result embed
            if winner_cult:
                embed = discord.Embed(
                    title="🏆 WAR ENDED - VICTORY!",
                    description=f"{winner_cult['cult_icon']} **{winner_cult['cult_name']}** has won the war against {loser_cult['cult_icon']} **{loser_cult['cult_name']}**!",
                    color=0x00ff00
                )
                embed.add_field(name="Final Scores", value=f"{winner_cult['cult_name']}: {winner_score:,.0f}\n{loser_cult['cult_name']}: {loser_score:,.0f}", inline=True)
            else:
                embed = discord.Embed(
                    title="🤝 WAR ENDED - TIE!",
                    description=f"The war between {attacker_cult['cult_icon']} **{attacker_cult['cult_name']}** and {defender_cult['cult_icon']} **{defender_cult['cult_name']}** ended in a tie!",
                    color=0xffa500
                )
                embed.add_field(name="Final Scores", value=f"{attacker_cult['cult_name']}: {attacker_score:,.0f}\n{defender_cult['cult_name']}: {defender_score:,.0f}", inline=True)
            
            embed.add_field(name="War Type", value=war["race_type"].title(), inline=True)
            
            # Get all members to notify
            all_members = set(attacker_cult["members"] + defender_cult["members"])
            ping_mentions = " ".join([f"<@{user_id}>" for user_id in all_members])
            
            # Find a channel to send the message (try to find the original channel or use first available)
            channel = None
            for ch in guild.text_channels:
                if ch.permissions_for(guild.me).send_messages:
                    channel = ch
                    break
            
            if channel:
                await channel.send(f"{ping_mentions}\n", embed=embed)
            
            # Send DMs to all members
            for user_id in all_members:
                try:
                    user = guild.get_member(user_id)
                    if user:
                        await user.send(embed=embed)
                except:
                    pass
            
        except Exception as e:
            logger.error(f"Error ending war automatically: {e}")
    
    async def calculate_war_score(self, cult, war):
        """Calculate cult's score for the war period"""
        total_score = 0
        
        for member_id in cult["members"]:
            if war["race_type"] in ["points", "both"]:
                points_result = await self.db.points.aggregate([
                    {"$match": {
                        "user_id": member_id,
                        "guild_id": war["guild_id"],
                        "timestamp": {"$gte": war["start_time"], "$lte": war["end_time"]}
                    }},
                    {"$group": {"_id": None, "total": {"$sum": "$amount"}}}
                ]).to_list(1)
                total_score += points_result[0]["total"] if points_result else 0
            
            if war["race_type"] in ["wins", "both"]:
                wins_result = await self.db.wins.aggregate([
                    {"$match": {
                        "user_id": member_id,
                        "guild_id": war["guild_id"],
                        "timestamp": {"$gte": war["start_time"], "$lte": war["end_time"]}
                    }},
                    {"$group": {"_id": None, "total": {"$sum": "$amount"}}}
                ]).to_list(1)
                total_score += wins_result[0]["total"] if wins_result else 0
        
        return total_score
    
    async def close(self):
        """Clean shutdown"""
        try:
            if self.reward_monitor:
                self.reward_monitor.cancel()
                logger.info("Reward monitoring stopped")
        except Exception as e:
            logger.error(f"Error stopping reward monitoring: {e}")
        
        try:
            if hasattr(self, 'war_monitor') and self.war_monitor:
                self.war_monitor.cancel()
                logger.info("War monitoring stopped")
        except Exception as e:
            logger.error(f"Error stopping war monitoring: {e}")
        
        try:
            if self.winlog_monitor:
                self.winlog_monitor.cancel()
                logger.info("Win log monitoring stopped")
        except Exception as e:
            logger.error(f"Error stopping winlog monitoring: {e}")
        
        try:
            if self.mongodb_client:
                self.mongodb_client.close()
                logger.info("MongoDB connection closed")
        except Exception as e:
            logger.error(f"Error closing MongoDB: {e}")
        
        await super().close()

# Health check server for Railway
async def health_check(request):
    return web.Response(text="Bot is running", status=200)

async def start_health_server():
    app = web.Application()
    app.router.add_get('/health', health_check)
    app.router.add_get('/', health_check)
    
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, '0.0.0.0', int(os.getenv('PORT', 8000)))
    await site.start()
    print(f"Health server started on port {os.getenv('PORT', 8000)}")

async def main():
    """Main function to run the bot"""
    bot = TerritorialBot()
    
    try:
        # Start health check server
        await start_health_server()
        
        discord_token = os.getenv('DISCORD_TOKEN')
        if not discord_token:
            logger.error("DISCORD_TOKEN not found in environment variables")
            return
        
        await bot.start(discord_token)
        
    except KeyboardInterrupt:
        logger.info("Bot shutdown requested")
    except Exception as e:
        logger.error(f"Bot error: {e}")
    finally:
        await bot.close()

if __name__ == "__main__":
    asyncio.run(main())





    # Send Messages - All commands
    # Use Slash Commands - Command system
    # Embed Links - All embeds
    # Read Message History - Context awareness
    # View Channels - Access channels
    # Manage Roles - Reward role system
    # Attach Files - Profile graphs/charts
    # Add Reactions - Interactive features
