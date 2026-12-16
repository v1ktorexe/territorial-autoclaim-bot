"""Shared, minimally formatted Components V2 message helpers."""
import discord

DEFAULT_STYLE = "old"


def plain_text(value, limit=150):
    text = str(value).replace("\u2014", "-").replace("\n", " ").replace("\r", " ")[:limit]
    return discord.utils.escape_mentions(discord.utils.escape_markdown(text, ignore_links=False))


def safe_heading(value, fallback="Response", limit=100):
    text = plain_text(value, limit).strip()
    return text if text and text.casefold() != "none" else fallback


def message_card(title, description, *, colour=0x5865F2, server_name=None):
    view = discord.ui.LayoutView(timeout=None)
    view.add_item(discord.ui.Container(
        discord.ui.TextDisplay(f"## {safe_heading(title)}"),
        discord.ui.Separator(),
        discord.ui.TextDisplay(description),
        discord.ui.Separator(),
        discord.ui.TextDisplay(f"-# {safe_heading(server_name, 'Server')}"),
        accent_colour=colour,
    ))
    return view


def legacy_embed(title, description, *, colour=0x5865F2, server_name=None):
    embed = discord.Embed(title=title, description=description, color=colour)
    footer = safe_heading(server_name, "Server")
    embed.set_footer(text=f"{footer} • Territorial Cults")
    return embed


async def get_embed_style(bot, guild_id, *, kind="command"):
    if kind != "winlog":
        return "old"
    if bot is None or bot.db is None or guild_id is None:
        return DEFAULT_STYLE
    settings = await bot.db.bot_settings.find_one({"guild_id": guild_id})
    if settings:
        value = settings.get("winlog_style" if kind == "winlog" else "embed_style")
        if value in ("old", "new"):
            return value
    if kind == "winlog":
        winlog = await bot.db.winlog_settings.find_one({"guild_id": guild_id})
        if winlog and winlog.get("style") in ("old", "new"):
            return winlog["style"]
    return DEFAULT_STYLE


async def private_card(interaction, title, description, *, colour=0x5865F2):
    style = await get_embed_style(interaction.client, interaction.guild_id)
    options = dict(ephemeral=True, allowed_mentions=discord.AllowedMentions.none())
    if style == "old":
        guild = getattr(interaction, "guild", None)
        options["embed"] = legacy_embed(
            title, description, colour=colour,
            server_name=getattr(guild, "name", None),
        )
    else:
        guild = getattr(interaction, "guild", None)
        options["view"] = message_card(
            title, description, colour=colour,
            server_name=getattr(guild, "name", None),
        )
    if interaction.response.is_done():
        await interaction.followup.send(**options)
    else:
        await interaction.response.send_message(**options)
