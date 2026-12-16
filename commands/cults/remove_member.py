import discord
from discord import app_commands
from discord.ext import commands

from utils.cult_components import cult_card, plain_text, private_card, run_cult_action


class RemoveMember(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @app_commands.command(name="remove_member", description="Kick a member from your cult (cult owner only)")
    @app_commands.guild_only()
    @app_commands.describe(
        member="Member to remove from your cult",
        member_id="Discord user ID, including a member who has left the server",
    )
    async def remove_member(self, interaction: discord.Interaction, member: discord.User = None, member_id: str = None):
        if (member is None) == (member_id is None):
            await private_card(interaction, "Choose a member", "Provide either member or member_id.")
            return
        try:
            target_id = member.id if member is not None else int(member_id)
            if target_id <= 0 or target_id >= 2 ** 64:
                raise ValueError
        except ValueError:
            await private_card(interaction, "Invalid member ID", "Enter a valid numeric Discord user ID.")
            return

        result = await run_cult_action(interaction, "remove", member_id=target_id)
        recipient = member or (result.member if result else None)
        if result and recipient:
            try:
                await recipient.send(
                    view=cult_card(
                        "Removed from cult",
                        f"You were removed from {plain_text(result.cult['cult_name'])} "
                        f"by <@{interaction.user.id}> in {plain_text(interaction.guild.name)}.",
                    ),
                    allowed_mentions=discord.AllowedMentions.none(),
                )
            except discord.HTTPException:
                pass


async def setup(bot):
    await bot.add_cog(RemoveMember(bot))
