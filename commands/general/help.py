import discord
from discord.ext import commands
from discord import app_commands

from utils.components import plain_text


HELP_CATEGORIES = {
    "General": ("Everyone", [
        ("help", "Show all commands"),
        ("coinflip", "Flip a coin"),
        ("cf_history", "Coinflip history"),
    ]),
    "Points and wins": ("Everyone • Graphs: Daily, Weekly, Monthly, All Time", [
        ("add", "Add points and one win"),
        ("remove", "Remove points and one win"),
        ("profile", "Stats; Points/Wins/Both graphs with time filters"),
        ("leaderboard", "Monthly or daily rankings"),
        ("leaderboard_week", "Last seven days"),
    ]),
    "Cults": ("Create/edit: Manager. Promote/kick/delete: cult owner.", [
        ("cult_list", "Permanent join, leave and refresh buttons"),
        ("join_cult", "Join a cult"),
        ("cult_info", "Members, leader and roles"),
        ("cult_stats", "All-time and monthly totals"),
        ("cult_leaderboard", "Cult rankings"),
        ("cult_create", "Create a cult"),
        ("edit_cult", "Edit details and roles"),
        ("promote_member", "Promote an officer"),
        ("remove_member", "Kick by member or member_id"),
        ("delete_cult", "Delete after removing all other members"),
    ]),
    "Wars and alliances": ("Wars: leaders/officers. Alliances: leaders.", [
        ("cult_war", "Start a timed points/wins race"),
        ("end_war", "End a war your cult started"),
        ("cult_alliance", "Propose an alliance"),
        ("end_alliance", "End an alliance"),
    ]),
    "Server management": ("Manager unless noted", [
        ("bot_manager", "Set the Manager role (admin)"),
        ("addscores_admin", "Add a member's points"),
        ("addwins_admin", "Add a member's wins"),
        ("removescores_admin", "Remove a member's points"),
        ("removewins_admin", "Remove a member's wins"),
        ("set_multiplier", "Set a points multiplier"),
        ("edit_multiplier", "Edit the active multiplier"),
        ("end_multiplier", "End the multiplier"),
        ("multiplier_info", "View the multiplier (everyone)"),
        ("switch_embed_style", "Old or new style for win logs"),
        ("set_winlog", "Set channel/clan (server owner)"),
        ("test_winlog", "Check win logs (server owner)"),
        ("account_linking", "Link an account (admin or Bot Manager)"),
        ("account_unlinking", "Unlink a member account (admin)"),
    ]),
    "Reward roles": ("Manager unless noted", [
        ("rolelist", "Reward requirements (everyone)"),
        ("rewardrole", "Create a milestone reward"),
        ("editrewardrole", "Edit threshold/channel"),
        ("deletereward", "Delete a reward setting"),
        ("listrewards", "View reward settings"),
        ("force_refresh_rewards", "Assign eligible roles (admin/Manager)"),
        ("debug_rewards", "Check eligibility (admin)"),
        ("cleanup_roles", "Keep highest roles (admin)"),
    ]),
}


class HelpView(discord.ui.LayoutView):
    def __init__(self, guild_name):
        super().__init__(timeout=None)
        count = sum(len(entries) for _, entries in HELP_CATEGORIES.values())
        card = discord.Embed(
            title="Bot Help",
            description=f"{plain_text(guild_name, 100)} • {count} commands",
            colour=0x5865F2,
        )
        for category, (note, entries) in HELP_CATEGORIES.items():
            text = "\n".join(f"`/{name}` - {description}" for name, description in entries)
            card.add_field(name=category, value=f"*{note}*\n{text}", inline=False)
        card.set_footer(text=plain_text(guild_name, 100))
        self.embed = card


class Help(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @app_commands.command(name="help", description="Show every command in one guide")
    async def help(self, interaction: discord.Interaction):
        view = HelpView(interaction.guild.name if interaction.guild else "Command guide")
        await interaction.response.send_message(embed=view.embed, allowed_mentions=discord.AllowedMentions.none())


async def setup(bot):
    await bot.add_cog(Help(bot))
