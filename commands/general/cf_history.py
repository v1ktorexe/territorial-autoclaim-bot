import discord
from discord.ext import commands
from discord import app_commands

class CoinflipHistoryView(discord.ui.View):
    def __init__(self, bot, guild_id):
        super().__init__(timeout=300)
        self.bot = bot
        self.guild_id = guild_id
        self.page = 0
        
    async def get_history_data(self):
        # Get coinflip history for this guild, paginated
        pipeline = [
            {"$match": {"guild_id": self.guild_id}},
            {"$sort": {"timestamp": -1}},
            {"$skip": self.page * 15},
            {"$limit": 15}
        ]
        
        return await self.bot.db.coinflip_history.aggregate(pipeline).to_list(15)
    
    async def update_embed(self, interaction):
        data = await self.get_history_data()
        
        if not data:
            embed = discord.Embed(
                description="No coinflip history found.",
                color=0x2b2d31
            )
        else:
            embed = discord.Embed(color=0xffd700)
            
            description = ""
            for entry in data:
                emoji = "🪙" if entry["result"] == "Heads" else "🔘"
                description += f"{emoji} <@{entry['user_id']}> - {entry['result']}\n"
            
            embed.description = description
        
        # Update button states
        self.prev_button.disabled = self.page == 0
        
        await interaction.response.edit_message(embed=embed, view=self)
    
    @discord.ui.button(label="◀", style=discord.ButtonStyle.secondary)
    async def prev_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        if self.page > 0:
            self.page -= 1
        await self.update_embed(interaction)
    
    @discord.ui.button(label="▶", style=discord.ButtonStyle.secondary)
    async def next_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.page += 1
        await self.update_embed(interaction)

class CoinflipHistory(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
    
    @app_commands.command(name="cf_history", description="Show coinflip history")
    async def cf_history(self, interaction: discord.Interaction):
        try:
            if self.bot.db is None:
                await interaction.response.send_message("❌ Database not available!", ephemeral=True)
                return
            
            if not interaction.guild:
                await interaction.response.send_message("❌ This command can only be used in servers!", ephemeral=True)
                return
            
            await interaction.response.defer()
            
            view = CoinflipHistoryView(self.bot, interaction.guild.id)
            
            # Get initial data
            data = await view.get_history_data()
            
            # Create initial embed
            if not data:
                embed = discord.Embed(
                    description="No coinflip history found.",
                    color=0x2b2d31
                )
            else:
                embed = discord.Embed(color=0xffd700)
                
                description = ""
                for entry in data:
                    emoji = "🪙" if entry["result"] == "Heads" else "🔘"
                    description += f"{emoji} <@{entry['user_id']}> - {entry['result']}\n"
                
                embed.description = description
            
            # Update button states
            view.prev_button.disabled = True
            
            await interaction.followup.send(embed=embed, view=view)
            
        except Exception as e:
            try:
                await interaction.followup.send("❌ An error occurred while loading history!", ephemeral=True)
            except:
                pass
            print(f"Error in cf_history command: {e}")

async def setup(bot):
    await bot.add_cog(CoinflipHistory(bot))
