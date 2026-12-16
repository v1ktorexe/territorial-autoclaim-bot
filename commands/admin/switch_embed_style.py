import logging

import discord
from discord import app_commands
from discord.ext import commands

from utils.components import private_card
from utils.permissions import check_bot_manager


logger = logging.getLogger("TerritorialBot")


class SwitchEmbedStyle(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @app_commands.command(
        name="switch_embed_style",
        description="Choose the style used for win logs",
    )
    @app_commands.guild_only()
    @app_commands.describe(style="Style used for win logs")
    @app_commands.choices(style=[
        app_commands.Choice(name="Old style", value="old"),
        app_commands.Choice(name="New style", value="new"),
    ])
    async def switch_embed_style(self, interaction: discord.Interaction, style: str):
        await interaction.response.defer(ephemeral=True, thinking=True)
        if interaction.guild is None:
            await private_card(interaction, "Server required", "Use this command in a server.")
            return
        if self.bot.db is None:
            await private_card(interaction, "Database unavailable", "Please try again shortly.")
            return
        try:
            if not await check_bot_manager(self.bot, interaction):
                await private_card(
                    interaction,
                    "Bot Manager required",
                    "You need this server's Bot Manager role to change the response style.",
                )
                return
            if style not in ("old", "new"):
                await private_card(interaction, "Invalid style", "Choose Old style or New style.")
                return

            await self.bot.db.bot_settings.update_one(
                {"guild_id": interaction.guild.id},
                {"$set": {"winlog_style": style}},
                upsert=True,
            )
            # Keep the legacy field in sync for older win-log settings and
            # deployments that still read it.
            await self.bot.db.winlog_settings.update_one(
                {"guild_id": interaction.guild.id}, {"$set": {"style": style}}, upsert=True,
            )
            await private_card(
                interaction,
                "Win-log style updated",
                f"Win logs will use the {style} style.",
            )
        except Exception:
            logger.exception("Could not update response style for guild %s", interaction.guild_id)
            await private_card(interaction, "Could not update style", "Please try again shortly.")


async def setup(bot):
    await bot.add_cog(SwitchEmbedStyle(bot))
