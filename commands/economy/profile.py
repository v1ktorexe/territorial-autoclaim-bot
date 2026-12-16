import asyncio
from datetime import datetime, timezone
from functools import partial
import logging

import discord
from discord import app_commands
from discord.ext import commands

from utils.components import plain_text, private_card
from utils.profile_graphs import (
    PERIODS, PERIOD_DETAILS, format_number, graph_pipeline, prepare_graphs, render_profile_graph,
)


logger = logging.getLogger("TerritorialBot")


class ProfileView(discord.ui.View):
    def __init__(self, bot, user, guild_id, guild_name, profile_data=None):
        super().__init__(timeout=300)
        self.bot = bot
        self.user = user
        self.guild_id = guild_id
        self.guild_name = guild_name
        self.profile_data = profile_data or {}
        self.page = "profile"
        self.graph_mode = "points"
        self.graph_period = "all"
        self.lifetime_text = ""
        self.message = None
        self.graph_lock = asyncio.Lock()
        self.rebuild()

    def rebuild(self):
        name = plain_text(self.user.display_name, 80)
        self.clear_items()
        if self.page == "graph":
            self.embed = discord.Embed(
                title=f"{name}'s Activity",
                description=f"{plain_text(self.guild_name, 100)} • {PERIOD_DETAILS[self.graph_period]} • UTC",
                colour=0x72B4FF,
            )
            self.embed.set_image(url="attachment://profile_graph.png")
        else:
            if self.page == "lifetime":
                self.embed = discord.Embed(title=f"{name}'s Monthly History", description=self.lifetime_text, colour=0x72B4FF)
            else:
                data = self.profile_data
                self.embed = discord.Embed(title=f"{name}'s Profile", colour=0x72B4FF)
                self.embed.add_field(
                    name="Points", value=f"{format_number(data.get('points', 0))} • Rank {data.get('points_rank', 'N/A')}", inline=True,
                )
                self.embed.add_field(
                    name="Wins", value=f"{format_number(data.get('wins', 0))} • Rank {data.get('wins_rank', 'N/A')}", inline=True,
                )
                self.embed.add_field(name="Cult", value=plain_text(data.get('cult', 'None')), inline=False)
                if data.get("reward"):
                    reward = data["reward"]
                    progress = max(0, min(1, data["points"] / reward["amount"]))
                    filled = int(progress * 10)
                    bar = "█" * filled + "░" * (10 - filled)
                    self.embed.add_field(
                        name="Next Reward", value=f"{plain_text(reward['name'])}\n{bar} "
                        f"{format_number(data['points'])}/{format_number(reward['amount'])} points ({progress:.1%})", inline=False,
                    )
                accounts = data.get("accounts", [])
                if accounts:
                    names = ", ".join(plain_text(account["account_name"], 10) for account in accounts[:30])
                    if len(accounts) > 30:
                        names += f" and {len(accounts) - 30} more"
                    self.embed.add_field(name="Linked Accounts", value=names, inline=False)
        self.embed.set_footer(text=plain_text(self.guild_name, 100))
        if self.page == "graph":
            for mode in ("points", "wins"):
                button = discord.ui.Button(label=mode.title(), style=discord.ButtonStyle.primary if mode == self.graph_mode else discord.ButtonStyle.secondary)
                button.callback = partial(self.show_graph, mode=mode)
                self.add_item(button)
            for period, label in PERIODS.items():
                button = discord.ui.Button(label=label, style=discord.ButtonStyle.primary if period == self.graph_period else discord.ButtonStyle.secondary)
                button.callback = partial(self.show_graph, period=period)
                self.add_item(button)
        else:
            for mode in ("points", "wins"):
                button = discord.ui.Button(label=f"{mode.title()} Graph", style=discord.ButtonStyle.primary)
                button.callback = partial(self.show_graph, mode=mode)
                self.add_item(button)
            lifetime = discord.ui.Button(label="Lifetime Stats", style=discord.ButtonStyle.secondary)
            lifetime.callback = self.show_lifetime
            self.add_item(lifetime)

    async def create_graph(self, mode, period="all"):
        if mode not in ("points", "wins") or period not in PERIODS:
            raise ValueError("Invalid graph selection")
        metrics = (mode,)
        now = datetime.now(timezone.utc)

        async def load(metric):
            collection = self.bot.db.points if metric == "points" else self.bot.db.wins
            rows = await collection.aggregate(graph_pipeline(self.user.id, self.guild_id, period, now)).to_list(1)
            return rows[0] if rows else {}

        packets = dict(zip(metrics, await asyncio.gather(*(load(metric) for metric in metrics))))
        graphs = prepare_graphs(packets, period, now)
        if not any(series.has_history for series in graphs.values()):
            return None
        return await asyncio.to_thread(render_profile_graph, graphs, self.user.display_name, self.guild_name, period)

    async def show_graph(self, interaction, *, mode=None, period=None):
        await interaction.response.defer()
        async with self.graph_lock:
            selected_mode = mode or self.graph_mode
            selected_period = period or self.graph_period
            previous = (self.page, self.graph_mode, self.graph_period)
            try:
                buffer = await self.create_graph(selected_mode, selected_period)
                if buffer is None:
                    await private_card(interaction, "No activity found", "No recorded data is available for this selection.")
                    return
                self.page, self.graph_mode, self.graph_period = "graph", selected_mode, selected_period
                self.rebuild()
                file = discord.File(buffer, filename="profile_graph.png")
                try:
                    self.message = await interaction.edit_original_response(
                        content=None, embed=self.embed, attachments=[file], view=self,
                        allowed_mentions=discord.AllowedMentions.none(),
                    )
                finally:
                    file.close()
                    buffer.close()
            except Exception:
                self.page, self.graph_mode, self.graph_period = previous
                self.rebuild()
                logger.exception("Could not render %s profile graph in guild %s", selected_mode, self.guild_id)
                await private_card(interaction, "Could not load graph", "Please try again shortly.")

    async def get_monthly_data(self, metric):
        collection = self.bot.db.points if metric == "points" else self.bot.db.wins
        results = await collection.aggregate([
            {"$match": {"user_id": self.user.id, "guild_id": self.guild_id}},
            {"$group": {"_id": {"year": {"$year": "$timestamp"}, "month": {"$month": "$timestamp"}},
                        "total": {"$sum": "$amount"}}},
        ]).to_list(None)
        return {(row["_id"]["year"], row["_id"]["month"]): row["total"] for row in results}

    async def show_lifetime(self, interaction):
        await interaction.response.defer()
        async with self.graph_lock:
            try:
                points, wins = await asyncio.gather(self.get_monthly_data("points"), self.get_monthly_data("wins"))
                months = sorted(set(points) | set(wins), reverse=True)
                lines = [f"{datetime(year, month, 1):%B %Y}: {format_number(points.get((year, month), 0))} points, "
                         f"{format_number(wins.get((year, month), 0))} wins" for year, month in months[:36]]
                if len(months) > 36:
                    lines.append("Showing the most recent 36 months.")
                self.lifetime_text = "\n".join(lines) or "No recorded activity."
                self.page = "lifetime"
                self.rebuild()
                self.message = await interaction.edit_original_response(
                    content=None, embed=self.embed, attachments=[], view=self,
                    allowed_mentions=discord.AllowedMentions.none(),
                )
            except Exception:
                logger.exception("Could not load profile history in guild %s", self.guild_id)
                await private_card(interaction, "Could not load history", "Please try again shortly.")

    async def on_timeout(self):
        async with self.graph_lock:
            for item in self.children:
                if isinstance(item, discord.ui.Button):
                    item.disabled = True
            if self.message:
                try:
                    await self.message.edit(view=self)
                except discord.HTTPException:
                    pass


class Profile(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @app_commands.command(name="profile", description="View a profile and polished activity summaries")
    @app_commands.describe(user="User to show (defaults to you)")
    @app_commands.guild_only()
    async def profile(self, interaction: discord.Interaction, user: discord.Member = None):
        await interaction.response.defer()
        if interaction.guild is None:
            await private_card(interaction, "Server required", "Use this command in a server.")
            return
        if self.bot.db is None:
            await private_card(interaction, "Database unavailable", "Please try again shortly.")
            return
        target = user or interaction.user
        guild_id = interaction.guild.id
        try:
            async def stats(collection):
                rankings = await collection.aggregate([
                    {"$match": {"guild_id": guild_id}},
                    {"$group": {"_id": "$user_id", "total": {"$sum": "$amount"}}},
                    {"$sort": {"total": -1}},
                ]).to_list(None)
                return next(((row["total"], index) for index, row in enumerate(rankings, 1) if row["_id"] == target.id), (0, "N/A"))

            (points, points_rank), (wins, wins_rank) = await asyncio.gather(stats(self.bot.db.points), stats(self.bot.db.wins))
            cult = await self.bot.db.cults.find_one({"guild_id": guild_id, "members": target.id, "active": True})
            reward = await self.bot.db.reward_roles.find_one({
                "guild_id": guild_id, "type": "points", "amount": {"$gt": points}, "active": True,
            }, sort=[("amount", 1)])
            accounts = await self.bot.db.account_links.find({"user_id": target.id, "guild_id": guild_id}).to_list(None)
            role = interaction.guild.get_role(reward["role_id"]) if reward else None
            data = {
                "points": points, "wins": wins, "points_rank": points_rank, "wins_rank": wins_rank,
                "cult": cult["cult_name"] if cult else "None", "accounts": accounts,
                "reward": {"amount": reward["amount"], "name": role.name if role else "Unknown role"} if reward else None,
            }
            view = ProfileView(self.bot, target, guild_id, interaction.guild.name, data)
            view.message = await interaction.followup.send(
                embed=view.embed, view=view, allowed_mentions=discord.AllowedMentions.none(), wait=True,
            )
        except Exception:
            logger.exception("Could not load profile in guild %s", guild_id)
            await private_card(interaction, "Could not load profile", "Please try again shortly.")


async def setup(bot):
    await bot.add_cog(Profile(bot))
