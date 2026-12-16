"""Minimal Components V2 cards and restart-safe cult-list controls."""
import logging

import discord

from utils.cult_membership import CultError, cult_membership
from utils.components import get_embed_style, legacy_embed, message_card as cult_card, plain_text, private_card


logger = logging.getLogger("TerritorialBot")
PAGE_SIZE = 5


async def run_cult_action(interaction, action, **options):
    # Interaction responses work in view-only channels. Do not require the
    # member's Send Messages permission or post through channel.send().
    await interaction.response.defer(ephemeral=True, thinking=True)
    if interaction.guild is None:
        await private_card(interaction, "Server required", "Use this action in a server.")
        return None
    if interaction.client.db is None:
        await private_card(interaction, "Database unavailable", "Please try again shortly.")
        return None
    try:
        service = cult_membership(interaction.client)
        result = await getattr(service, action)(interaction.guild, interaction.user, **options)
    except CultError as error:
        await private_card(interaction, "Cult action unavailable", str(error))
        return None
    except Exception:
        logger.exception("Cult action %s failed in guild %s", action, interaction.guild_id)
        await private_card(interaction, "Could not complete action", "Please try again shortly.")
        return None

    description = f"{plain_text(result.cult['cult_name'])}\n\n{result.description}"
    if result.role_note:
        description += f"\n\n{result.role_note}"
    await private_card(interaction, result.title, description)
    return result


class CultJoinButton(discord.ui.DynamicItem[discord.ui.Button], template=r"join_cult_(?P<cult_id>[0-9a-fA-F]{24})"):
    def __init__(self, cult_id, label="Join cult"):
        self.cult_id = cult_id
        super().__init__(discord.ui.Button(
            label=label[:80], style=discord.ButtonStyle.secondary, custom_id=f"join_cult_{cult_id}",
        ))

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["cult_id"], item.label or "Join cult")

    async def callback(self, interaction):
        await run_cult_action(interaction, "join", cult_id=self.cult_id)


class CultLeaveButton(discord.ui.DynamicItem[discord.ui.Button], template=r"leave_cult"):
    def __init__(self):
        super().__init__(discord.ui.Button(
            label="Leave cult", style=discord.ButtonStyle.danger, custom_id="leave_cult",
        ))

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls()

    async def callback(self, interaction):
        await run_cult_action(interaction, "leave")


class CultListPageButton(
    discord.ui.DynamicItem[discord.ui.Button],
    template=r"cult_list:(?P<guild_id>[0-9]+):(?P<page>[0-9]+):(?P<action>previous|next|refresh)",
):
    def __init__(self, guild_id, page, action, *, disabled=False):
        self.guild_id = guild_id
        self.page = page
        self.action = action
        super().__init__(discord.ui.Button(
            label=action.capitalize(), style=discord.ButtonStyle.secondary, disabled=disabled,
            custom_id=f"cult_list:{guild_id}:{page}:{action}",
        ))

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["guild_id"]), int(match["page"]), match["action"])

    async def callback(self, interaction):
        if interaction.guild is None or interaction.guild_id != self.guild_id:
            await private_card(interaction, "Different server", "This cult list belongs to another server.")
            return
        # Acknowledge the component without creating a public channel message.
        await interaction.response.defer()
        if interaction.client.db is None:
            await private_card(interaction, "Database unavailable", "Please try again shortly.")
            return
        try:
            embed, view = await current_cult_list(interaction.client, interaction.guild, self.page)
            if embed is None:
                await interaction.edit_original_response(
                    content=None, embeds=[], attachments=[], view=view,
                    allowed_mentions=discord.AllowedMentions.none(),
                )
            else:
                await interaction.edit_original_response(
                    content=None, embed=embed, attachments=[], view=view,
                    allowed_mentions=discord.AllowedMentions.none(),
                )
        except Exception:
            logger.exception("Could not refresh cult list in guild %s", self.guild_id)
            await private_card(interaction, "Could not refresh list", "Please try again shortly.")


class CultListView(discord.ui.LayoutView):
    def __init__(self, guild, cults, page=0):
        super().__init__(timeout=None)
        pages = max(1, (len(cults) + PAGE_SIZE - 1) // PAGE_SIZE)
        page = max(0, min(page, pages - 1))
        visible = cults[page * PAGE_SIZE:(page + 1) * PAGE_SIZE]
        lines = []
        for index, cult in enumerate(visible, page * PAGE_SIZE + 1):
            lines.append(
                f"{index}. {plain_text(cult['cult_name'], 50)}\n"
                f"Owner <@{cult['cult_leader_id']}> • Members {len(set(cult.get('members', [])))}\n"
                f"{plain_text(cult.get('cult_description', ''), 100)}"
            )
        card = discord.ui.Container(
            discord.ui.TextDisplay(f"## Cults\n{plain_text(guild.name)}"),
            discord.ui.Separator(),
            discord.ui.TextDisplay("\n\n".join(lines) if lines else "No active cults in this server."),
            accent_colour=0x5865F2,
        )
        rows = []
        if visible:
            row = discord.ui.ActionRow()
            for cult in visible:
                label = f"Join {cult['cult_name']}".replace("\u2014", "-").replace("\n", " ")
                row.add_item(CultJoinButton(str(cult["_id"]), label))
            rows.append(row)
        controls = discord.ui.ActionRow(CultLeaveButton())
        if pages > 1:
            controls.add_item(CultListPageButton(guild.id, max(0, page - 1), "previous", disabled=page == 0))
            controls.add_item(CultListPageButton(guild.id, page + 1, "next", disabled=page == pages - 1))
        controls.add_item(CultListPageButton(guild.id, page, "refresh"))
        rows.append(controls)
        card.add_item(discord.ui.TextDisplay(
            f"-# Page {page + 1} of {pages} • Choose a cult to join. Only you see membership responses."
        ))
        self.add_item(card)
        for row in rows:
            self.add_item(row)


class CultListLegacyView(discord.ui.View):
    def __init__(self, guild, cults, page=0):
        super().__init__(timeout=None)
        pages = max(1, (len(cults) + PAGE_SIZE - 1) // PAGE_SIZE)
        page = max(0, min(page, pages - 1))
        visible = cults[page * PAGE_SIZE:(page + 1) * PAGE_SIZE]
        for cult in visible:
            self.add_item(CultJoinButton(str(cult["_id"]), f"Join {cult['cult_name']}"))
        self.add_item(CultLeaveButton())
        if pages > 1:
            self.add_item(CultListPageButton(guild.id, max(0, page - 1), "previous", disabled=page == 0))
            self.add_item(CultListPageButton(guild.id, page + 1, "next", disabled=page == pages - 1))
        self.add_item(CultListPageButton(guild.id, page, "refresh"))


def cult_list_embed(guild, cults, page=0):
    pages = max(1, (len(cults) + PAGE_SIZE - 1) // PAGE_SIZE)
    page = max(0, min(page, pages - 1))
    visible = cults[page * PAGE_SIZE:(page + 1) * PAGE_SIZE]
    lines = []
    for index, cult in enumerate(visible, page * PAGE_SIZE + 1):
        lines.append(
            f"**{index}. {plain_text(cult['cult_name'], 50)}**\n"
            f"Owner <@{cult['cult_leader_id']}> • Members {len(set(cult.get('members', [])))}\n"
            f"{plain_text(cult.get('cult_description', ''), 100)}"
        )
    description = "\n\n".join(lines) if lines else "No active cults in this server."
    embed = legacy_embed(
        f"Cults | {plain_text(guild.name)}", description,
        colour=0x5865F2, server_name=guild.name,
    )
    embed.set_footer(text=f"{plain_text(guild.name)} • Page {page + 1} of {pages} • Use the buttons below to join or leave")
    return embed


async def current_cult_list(bot, guild, page=0):
    cults = await bot.db.cults.find({"guild_id": guild.id, "active": True}).sort([
        ("cult_name", 1), ("_id", 1),
    ]).to_list(None)
    if await get_embed_style(bot, guild.id) == "old":
        return cult_list_embed(guild, cults, page), CultListLegacyView(guild, cults, page)
    return None, CultListView(guild, cults, page)


PERSISTENT_CULT_ITEMS = (CultJoinButton, CultLeaveButton, CultListPageButton)
