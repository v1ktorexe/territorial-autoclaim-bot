import discord
from discord.ext import commands
from discord import app_commands
from datetime import datetime, timezone

class AccountUnlinking(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
    
    async def account_autocomplete(self, interaction: discord.Interaction, current: str):
        """Autocomplete for linked accounts of the selected user"""
        try:
            if not interaction.guild or self.bot.db is None:
                return []
            
            # Get the user parameter value from the interaction namespace
            user = interaction.namespace.user
            if not user:
                return []
            
            # Find all linked accounts for this user in this guild
            linked_accounts = await self.bot.db.account_links.find({
                "user_id": user.id,
                "guild_id": interaction.guild.id
            }).to_list(None)
            
            if not linked_accounts:
                return [app_commands.Choice(name="No linked accounts found", value="none")]
            
            # Filter by current input and return choices
            choices = []
            for link in linked_accounts:
                account_name = link["account_name"]
                if current.lower() in account_name.lower():
                    # Show account name with link timestamp
                    linked_date = link.get("timestamp")
                    if linked_date:
                        display_name = f"{account_name} (linked {linked_date.strftime('%Y-%m-%d')})"
                    else:
                        display_name = account_name
                    
                    choices.append(app_commands.Choice(name=display_name[:100], value=account_name))
            
            return choices[:25]  # Discord limit
            
        except Exception as e:
            print(f"Error in account autocomplete: {e}")
            return []
    
    @app_commands.command(name="account_unlinking", description="Unlink territorial.io account from Discord user")
    @app_commands.describe(
        user="Discord user to unlink account from",
        account_name="Select the linked account to unlink"
    )
    @app_commands.autocomplete(account_name=account_autocomplete)
    async def account_unlinking(self, interaction: discord.Interaction, user: discord.Member, account_name: str):
        try:
            # Check if user is authorized
            if interaction.user.id != 780678948949721119 and not interaction.user.guild_permissions.administrator:
                await interaction.response.send_message("❌ You need Administrator permission to use this command!", ephemeral=True)
                return
            
            # Check database availability
            if self.bot.db is None:
                await interaction.response.send_message("❌ Database not available!", ephemeral=True)
                return
            
            if not interaction.guild:
                await interaction.response.send_message("❌ This command can only be used in servers!", ephemeral=True)
                return
            
            # Check for invalid selection
            if account_name == "none":
                await interaction.response.send_message("❌ No linked accounts found for this user!", ephemeral=True)
                return
            
            # Find the specific account link
            existing_link = await self.bot.db.account_links.find_one({
                "user_id": user.id,
                "guild_id": interaction.guild.id,
                "account_name": account_name
            })
            
            if not existing_link:
                await interaction.response.send_message("❌ Account link not found! Please try again.", ephemeral=True)
                return
            
            # Remove account link
            result = await self.bot.db.account_links.delete_one({
                "user_id": user.id,
                "guild_id": interaction.guild.id,
                "account_name": account_name
            })
            
            if result.deleted_count == 0:
                await interaction.response.send_message("❌ Failed to unlink account!", ephemeral=True)
                return
            
            # Send DM to unlinked user
            try:
                embed = discord.Embed(
                    title="🔗 Account Unlinked",
                    description=f"Your territorial.io account `{account_name}` has been unlinked from {self.bot.user.name} in {interaction.guild.name}.",
                    color=0xff0000
                )
                embed.add_field(name="Unlinked by", value=interaction.user.display_name, inline=True)
                await user.send(embed=embed)
            except:
                pass
            
            # Confirm to command user
            embed = discord.Embed(
                title="✅ Account Unlinked",
                description=f"Successfully unlinked `{account_name}` from {user.mention}",
                color=0x00ff00
            )
            
            # Check if user has more linked accounts
            remaining_links = await self.bot.db.account_links.count_documents({
                "user_id": user.id,
                "guild_id": interaction.guild.id
            })
            
            if remaining_links > 0:
                embed.set_footer(text=f"{user.display_name} has {remaining_links} more linked account(s)")
            
            await interaction.response.send_message(embed=embed)
            
        except Exception as e:
            try:
                await interaction.response.send_message("❌ An error occurred!", ephemeral=True)
            except:
                await interaction.followup.send("❌ An error occurred!", ephemeral=True)
            print(f"Error in account_unlinking: {e}")
            import traceback
            traceback.print_exc()

async def setup(bot):
    await bot.add_cog(AccountUnlinking(bot))
