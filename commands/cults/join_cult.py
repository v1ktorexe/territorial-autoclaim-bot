import discord
from discord import app_commands
from discord.ext import commands

from utils.cult_components import run_cult_action


class JoinCult(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    async def cult_autocomplete(self, interaction: discord.Interaction, current: str):
        if interaction.guild is None or self.bot.db is None:
            return []
        cults = await self.bot.db.cults.find({
            "guild_id": interaction.guild.id, "active": True,
        }).to_list(None)
        return [
            app_commands.Choice(name=cult["cult_name"][:100], value=cult["cult_name"])
            for cult in cults if current.casefold() in cult["cult_name"].casefold()
        ][:25]

    @app_commands.command(name="join_cult", description="Join a cult")
    @app_commands.guild_only()
    @app_commands.describe(cult_name="Select a cult to join")
    @app_commands.autocomplete(cult_name=cult_autocomplete)
    async def join_cult(self, interaction: discord.Interaction, cult_name: str):
        await run_cult_action(interaction, "join", cult_name=cult_name)


async def setup(bot):
    await bot.add_cog(JoinCult(bot))
