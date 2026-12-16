import logging

import discord
from discord import app_commands
from discord.ext import commands

from utils.cult_components import PERSISTENT_CULT_ITEMS, current_cult_list, private_card


logger = logging.getLogger("TerritorialBot")


class CultList(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    async def cog_load(self):
        # Called by extension loading on every startup, before command sync.
        # Dynamic IDs also restore buttons on older, untracked list messages.
        self.bot.add_dynamic_items(*PERSISTENT_CULT_ITEMS)

    async def cog_unload(self):
        self.bot.remove_dynamic_items(*PERSISTENT_CULT_ITEMS)

    @app_commands.command(name="cult_list", description="Browse cults with permanent join and leave buttons")
    @app_commands.guild_only()
    async def cult_list(self, interaction: discord.Interaction):
        if interaction.guild is None:
            await private_card(interaction, "Server required", "Use this command in a server.")
            return
        if self.bot.db is None:
            await private_card(interaction, "Database unavailable", "Please try again shortly.")
            return
        await interaction.response.defer()
        try:
            embed, view = await current_cult_list(self.bot, interaction.guild)
            if embed is None:
                await interaction.followup.send(view=view, allowed_mentions=discord.AllowedMentions.none())
            else:
                await interaction.followup.send(embed=embed, view=view, allowed_mentions=discord.AllowedMentions.none())
        except Exception:
            logger.exception("Could not list cults in guild %s", interaction.guild_id)
            await private_card(interaction, "Could not load cults", "Please try again shortly.")


async def setup(bot):
    await bot.add_cog(CultList(bot))
