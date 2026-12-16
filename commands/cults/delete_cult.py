import discord
from discord import app_commands
from discord.ext import commands

from utils.cult_components import run_cult_action


class DeleteCult(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @app_commands.command(name="delete_cult", description="Delete your cult after removing all other members (cult owner only)")
    @app_commands.guild_only()
    async def delete_cult(self, interaction: discord.Interaction):
        await run_cult_action(interaction, "delete")


async def setup(bot):
    await bot.add_cog(DeleteCult(bot))
