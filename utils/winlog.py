"""Two victory designs backed by the same claim and unclaim behavior."""
import asyncio
from datetime import datetime, timedelta, timezone
from functools import partial
import logging
from urllib.parse import quote

import discord

from utils.winlog_claims import WinLogClaims


logger = logging.getLogger("TerritorialBot")


def display_text(value, limit=150):
    text = str(value).replace("\n", " ").replace("\r", " ").replace("\u2014", "-").replace("\u2192", "->")[:limit]
    return discord.utils.escape_mentions(discord.utils.escape_markdown(text, ignore_links=False))


def account_link(name):
    label = name.replace("\n", " ").replace("\r", " ").replace("\u2014", "-")
    label = "".join("\\" + char if char in "\\`*_[]()~|>" else char for char in label)
    return f"[{discord.utils.escape_mentions(label)}](https://territorial.io/?account={quote(name, safe='')})"


class WinLogClaimActions:
    def __init__(self, bot, *, guild_id, log_id, points, server_multiplier,
                 clan_name, map_name, is_contest, player_count, prev_points, curr_points):
        super().__init__(timeout=300)
        self.bot = bot
        self.guild_id = guild_id
        self.server_name = "Server"
        self.claims = WinLogClaims(bot, guild_id, log_id, points, server_multiplier)
        self.clan_name = clan_name
        self.map_name = map_name
        self.is_contest = is_contest
        self.player_count = player_count
        self.prev_points = prev_points
        self.curr_points = curr_points
        self.claimed_users = {}
        self.message = None
        self.expires_at = datetime.now(timezone.utc) + timedelta(minutes=5)
        self.expired = False
        self.page = 0
        self.lock = asyncio.Lock()
        self.rebuild()

    def claim_pages(self):
        lines = []
        for user_id, claim in self.claimed_users.items():
            effective_multiplier = claim["claim_multiplier"] * claim["server_multiplier"]
            badge = f"`Claim {effective_multiplier:g}x`"
            names = claim.get("account_names", [])
            if not names:
                lines.append(f"<@{user_id}> {badge}")
            else:
                # Keep every winning account accessible without oversized rows.
                for start in range(0, len(names), 4):
                    links = ", ".join(account_link(name) for name in names[start:start + 4])
                    lines.append(f"<@{user_id}> {links} {badge}")

        pages, current = [], []
        length = 0
        for line in lines:
            if current and (length + len(line) + 1 > 2600 or len(current) >= 10):
                pages.append("\n".join(current))
                current, length = [], 0
            current.append(line)
            length += len(line) + 1
        if current:
            pages.append("\n".join(current))
        return pages or ["No claims yet."]

    def rebuild(self):
        pages = self.claim_pages()
        self.page = min(self.page, len(pages) - 1)
        points = self.claims.base_points * self.claims.server_multiplier
        details = f"Map\n{display_text(self.map_name)}\n\nPoints\n{points:,.1f} per 1x claim"
        if self.claims.server_multiplier != 1:
            details += f"\n-# {self.claims.base_points:,.1f} base points x {self.claims.server_multiplier:g}x server multiplier"
        if self.is_contest:
            details += "\n-# Contest bonus included: 2x"

        clan_heading = display_text(self.clan_name) if self.clan_name not in (None, "", "None") else "Clan Victory"
        card = discord.ui.Container(
            discord.ui.TextDisplay(f"## \U0001f3c6 Clan Victory\n{clan_heading}"),
            discord.ui.Separator(),
            discord.ui.TextDisplay(details),
            discord.ui.TextDisplay(
                f"-# {self.player_count} players \u2022 Clan points: {display_text(self.prev_points, 30)} -> {display_text(self.curr_points, 30)}"
            ),
            discord.ui.Separator(),
            discord.ui.TextDisplay(f"### Claimed by \u00b7 {len(self.claimed_users)}\n{pages[self.page]}"),
            accent_colour=0x64748B if self.expired else 0x2ECC71,
        )

        action_rows = [discord.ui.ActionRow(*self.claim_buttons())]
        if len(pages) > 1:
            action_rows.append(discord.ui.ActionRow(*self.page_buttons(len(pages))))

        status = "Claims closed" if self.expired else f"Claim or unclaim until <t:{int(self.expires_at.timestamp())}:t>"
        card.add_item(discord.ui.TextDisplay(f"-# {status} \u2022 Claim badges include the server multiplier"))
        card.add_item(discord.ui.Separator())
        card.add_item(discord.ui.TextDisplay(f"-# {display_text(self.server_name, 100)}"))
        self.clear_items()
        self.add_item(card)
        for row in action_rows:
            self.add_item(row)

    def claim_buttons(self):
        buttons = []
        for label, multiplier, style in (
            ("Boosting 0.7x", 0.7, discord.ButtonStyle.secondary),
            ("Claim 1x", 1.0, discord.ButtonStyle.primary),
            ("Duo 1.3x", 1.3, discord.ButtonStyle.success),
            ("Solo 1.5x", 1.5, discord.ButtonStyle.primary),
            ("Unclaim", None, discord.ButtonStyle.danger),
        ):
            button = discord.ui.Button(
                label=label, style=style, disabled=self.expired,
                custom_id=f"winlog:claim:{multiplier}",
            )
            button.callback = partial(self.change_claim, multiplier=multiplier)
            buttons.append(button)
        return buttons

    def page_buttons(self, page_count):
        buttons = []
        for label, step, disabled in (
            ("Previous", -1, self.page == 0),
            (f"{self.page + 1} / {page_count}", 0, True),
            ("Next", 1, self.page == page_count - 1),
        ):
            button = discord.ui.Button(
                label=label, style=discord.ButtonStyle.secondary,
                custom_id=f"winlog:page:{step}", disabled=disabled or self.expired,
            )
            button.callback = partial(self.turn_page, step=step)
            buttons.append(button)
        return buttons

    def message_payload(self):
        return {"view": self}

    async def auto_claim(self, clan_winners, account_links):
        links = {}
        for link in account_links:
            links.setdefault(link["account_name"].casefold(), link["user_id"])
        winners = {}
        seen_accounts = set()
        for name in clan_winners:
            key = name.casefold()
            if key in links and key not in seen_accounts:
                winners.setdefault(links[key], []).append(name)
                seen_accounts.add(key)

        async with self.lock:
            for user_id, accounts in winners.items():
                try:
                    # Auto-claim always uses 1.0x multiplier, never 0.7x
                    change = await self.claims.change(user_id, 1.0, accounts=accounts, automatic=True)
                    self.remember(user_id, change.claim)
                except Exception:
                    logger.exception("Auto-claim failed for user %s in guild %s", user_id, self.guild_id)
            self.rebuild()

    async def send(self, channel):
        # The full claim window starts after automatic credits have finished.
        self.expires_at = datetime.now(timezone.utc) + timedelta(minutes=5)
        self.server_name = display_text(getattr(getattr(channel, "guild", None), "name", "Server"), 100)
        self.rebuild()
        self.message = await channel.send(**self.message_payload(), allowed_mentions=discord.AllowedMentions.none())
        
        # Start auto-expiry background task
        asyncio.create_task(self._auto_expire())
        
        return self.message
    
    async def _auto_expire(self):
        """Automatically expire the view after 5 minutes"""
        try:
            await asyncio.sleep(300)  # 5 minutes
            await self.on_timeout()
        except Exception:
            pass

    def remember(self, user_id, claim):
        if claim is None:
            self.claimed_users.pop(user_id, None)
        else:
            self.claimed_users[user_id] = claim

    async def refresh_message(self):
        self.rebuild()
        if self.message:
            try:
                await self.message.edit(**self.message_payload(), allowed_mentions=discord.AllowedMentions.none())
            except discord.HTTPException:
                logger.exception("Could not refresh win-log message in guild %s", self.guild_id)

    async def interaction_check(self, interaction):
        if interaction.guild_id != self.guild_id:
            await interaction.response.send_message("This victory belongs to another server.", ephemeral=True)
            return False
        remaining = (self.expires_at - datetime.now(timezone.utc)).total_seconds()
        if self.expired or remaining <= 0:
            await interaction.response.send_message("The claim window has closed.", ephemeral=True)
            await self.on_timeout()
            return False
        # discord.py normally extends timeouts after clicks. Keep a fixed deadline.
        self.timeout = remaining
        return True

    async def change_claim(self, interaction, *, multiplier):
        await interaction.response.defer(ephemeral=True, thinking=True)
        async with self.lock:
            if self.expired or datetime.now(timezone.utc) >= self.expires_at:
                await interaction.followup.send("The claim window has closed.", ephemeral=True)
                return
            try:
                change = await self.claims.change(interaction.user.id, multiplier)
            except Exception:
                logger.exception("Win-log claim update failed for user %s", interaction.user.id)
                await interaction.followup.send("Could not update your claim. Please try again.", ephemeral=True)
                return

            self.remember(interaction.user.id, change.claim)
            if self.message is None:
                self.message = interaction.message
            await self.refresh_message()

            if change.reason == "not_claimed":
                text = "You have no active claim on this victory."
            elif change.reason == "already_claimed":
                text = f"You already claimed {change.claim['claim_multiplier']:g}x. Choose a higher claim or use Unclaim."
            elif change.reason == "unclaimed":
                text = f"Claim removed: {-change.points_delta:,.1f} points and 1 win reversed."
            else:
                claim = change.claim
                text = (
                    f"Claim {'upgraded' if change.reason == 'upgraded' else 'confirmed'}: "
                    f"{claim['amount']:,.1f} points and 1 win total.\n"
                    f"{claim['base_amount']:,.1f} base x {claim['claim_multiplier']:g}x claim x "
                    f"{claim['server_multiplier']:g}x server."
                )
                if change.reason == "upgraded":
                    text += f"\nAdded {change.points_delta:,.1f} points to your previous claim."
            await interaction.followup.send(text, ephemeral=True)

    async def turn_page(self, interaction, *, step):
        await interaction.response.defer()
        async with self.lock:
            if not self.expired:
                self.page = max(0, self.page + step)
                await self.refresh_message()

    async def on_timeout(self):
        async with self.lock:
            if not self.expired:
                self.expired = True
                await self.refresh_message()
            self.stop()


class WinLogClaimView(WinLogClaimActions, discord.ui.LayoutView):
    """Current Components V2 design."""


class LegacyWinLogClaimView(WinLogClaimActions, discord.ui.View):
    """Original embed design with linked account names and claim badges."""

    def rebuild(self):
        pages = self.claim_pages()
        self.page = min(self.page, len(pages) - 1)
        clan = display_text(self.clan_name)
        map_name = display_text(self.map_name)
        points = self.claims.base_points
        if self.is_contest:
            description = (
                f"[{clan}] won on {map_name} (Contest)\n"
                f"{self.player_count} players x2 = {points:g} points available to claim!"
            )
        else:
            description = f"[{clan}] won on {map_name}\n{points:g} points available to claim!"
        description += f"\n[{display_text(self.prev_points, 30)} -> {display_text(self.curr_points, 30)}]"
        self.embed = discord.Embed(
            title="\u23f0 Win Log Expired" if self.expired else "\U0001f3c6 Win Log",
            description=description, colour=0x808080 if self.expired else 0x00FF00,
        )

        # Embed fields have a smaller limit than Components V2 text displays.
        chunk, chunks = [], []
        size = 0
        for line in pages[self.page].splitlines():
            if chunk and size + len(line) + 1 > 1000:
                chunks.append("\n".join(chunk))
                chunk, size = [], 0
            chunk.append(line)
            size += len(line) + 1
        if chunk:
            chunks.append("\n".join(chunk))
        for index, value in enumerate(chunks):
            self.embed.add_field(name="Claimed by" if index == 0 else "Claimed by (Cont.)", value=value, inline=False)
        self.embed.set_footer(text=(
            f"{self.server_name} \u2022 "
            + ("This win log has expired" if self.expired else "Click to claim points \u2022 Expires in 5 minutes")
        ))

        self.clear_items()
        for button in self.claim_buttons():
            button.row = 0
            self.add_item(button)
        if len(pages) > 1:
            for button in self.page_buttons(len(pages)):
                button.row = 1
                self.add_item(button)

    def message_payload(self):
        return {"embed": self.embed, "view": self}



# ==================== TEST MODE VIEWS ====================
# These views simulate claims without actually crediting points/wins

class TestWinLogClaimActions(WinLogClaimActions):
    """Test mode version that doesn't credit actual points/wins"""
    
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.test_mode = True
    
    def rebuild(self):
        pages = self.claim_pages()
        self.page = min(self.page, len(pages) - 1)
        points = self.claims.base_points * self.claims.server_multiplier
        details = f"Map\n{display_text(self.map_name)}\n\nPoints\n{points:,.1f} per 1x claim"
        if self.claims.server_multiplier != 1:
            details += f"\n-# {self.claims.base_points:,.1f} base points x {self.claims.server_multiplier:g}x server multiplier"
        if self.is_contest:
            details += "\n-# Contest bonus included: 2x"

        clan_heading = display_text(self.clan_name) if self.clan_name not in (None, "", "None") else "Clan Victory"
        card = discord.ui.Container(
            discord.ui.TextDisplay(f"## \U0001f9ea TEST WIN LOG\n{clan_heading}"),
            discord.ui.Separator(),
            discord.ui.TextDisplay(details),
            discord.ui.TextDisplay(
                f"-# {self.player_count} players \u2022 Clan points: {display_text(self.prev_points, 30)} -> {display_text(self.curr_points, 30)}"
            ),
            discord.ui.Separator(),
            discord.ui.TextDisplay(f"### Claimed by \u00b7 {len(self.claimed_users)}\n{pages[self.page]}"),
            discord.ui.Separator(),
            discord.ui.TextDisplay("\u26a0\ufe0f TEST MODE: Claims will NOT credit actual points or wins"),
            accent_colour=0xFFA500 if not self.expired else 0x64748B,  # Orange for test mode
        )

        action_rows = [discord.ui.ActionRow(*self.claim_buttons())]
        if len(pages) > 1:
            action_rows.append(discord.ui.ActionRow(*self.page_buttons(len(pages))))

        status = "Claims closed" if self.expired else f"Test claims until <t:{int(self.expires_at.timestamp())}:t>"
        card.add_item(discord.ui.TextDisplay(f"-# {status} \u2022 This is for DISPLAY/TESTING only"))
        card.add_item(discord.ui.Separator())
        card.add_item(discord.ui.TextDisplay(f"-# {display_text(self.server_name, 100)}"))
        self.clear_items()
        self.add_item(card)
        for row in action_rows:
            self.add_item(row)
    
    async def auto_claim(self, clan_winners, account_links):
        """Simulate auto-claim without database writes"""
        links = {}
        for link in account_links:
            links.setdefault(link["account_name"].casefold(), link["user_id"])
        winners = {}
        seen_accounts = set()
        for name in clan_winners:
            key = name.casefold()
            if key in links and key not in seen_accounts:
                winners.setdefault(links[key], []).append(name)
                seen_accounts.add(key)

        async with self.lock:
            for user_id, accounts in winners.items():
                try:
                    # Simulate claim data without database interaction
                    mock_claim = {
                        "user_id": user_id,
                        "claim_multiplier": 1.0,
                        "server_multiplier": self.claims.server_multiplier,
                        "base_amount": self.claims.base_points,
                        "amount": self.claims.base_points * self.claims.server_multiplier * 1.0,
                        "account_names": accounts,
                        "active": True,
                    }
                    self.remember(user_id, mock_claim)
                except Exception:
                    logger.exception("Test auto-claim simulation failed for user %s", user_id)
            self.rebuild()
    
    async def change_claim(self, interaction, *, multiplier):
        """Simulate claim change without database writes"""
        await interaction.response.defer(ephemeral=True, thinking=True)
        async with self.lock:
            if self.expired or datetime.now(timezone.utc) >= self.expires_at:
                await interaction.followup.send("\u26a0\ufe0f The test claim window has closed.", ephemeral=True)
                return
            
            try:
                user_id = interaction.user.id
                current_claim = self.claimed_users.get(user_id)
                
                # Unclaim
                if multiplier is None:
                    if not current_claim:
                        await interaction.followup.send("\u26a0\ufe0f **TEST MODE**: You have no active test claim.", ephemeral=True)
                        return
                    
                    self.remember(user_id, None)
                    await self.refresh_message()
                    
                    points_removed = current_claim["amount"]
                    await interaction.followup.send(
                        f"\U0001f9ea **TEST MODE**: Claim removed (simulated)\n"
                        f"Would have reversed: {points_removed:,.1f} points and 1 win\n"
                        f"\u26a0\ufe0f No actual database changes made",
                        ephemeral=True
                    )
                    return
                
                # Check if already claimed at this level
                if current_claim and current_claim["claim_multiplier"] >= multiplier:
                    if current_claim["claim_multiplier"] == multiplier:
                        await interaction.followup.send(
                            f"\u26a0\ufe0f **TEST MODE**: You already claimed {multiplier:g}x\n"
                            f"No actual points were credited",
                            ephemeral=True
                        )
                    else:
                        await interaction.followup.send(
                            f"\u26a0\ufe0f **TEST MODE**: You already claimed {current_claim['claim_multiplier']:g}x\n"
                            f"Cannot downgrade to {multiplier:g}x\n"
                            f"No actual points were credited",
                            ephemeral=True
                        )
                    return
                
                # Calculate simulated points
                old_amount = current_claim["amount"] if current_claim else 0
                new_amount = self.claims.base_points * self.claims.server_multiplier * multiplier
                points_delta = new_amount - old_amount
                
                # Create mock claim
                mock_claim = {
                    "user_id": user_id,
                    "claim_multiplier": multiplier,
                    "server_multiplier": self.claims.server_multiplier,
                    "base_amount": self.claims.base_points,
                    "amount": new_amount,
                    "account_names": current_claim.get("account_names", []) if current_claim else [],
                    "active": True,
                }
                
                self.remember(user_id, mock_claim)
                await self.refresh_message()
                
                # Send feedback
                if current_claim:
                    await interaction.followup.send(
                        f"\U0001f9ea **TEST MODE**: Claim upgraded (simulated)\n"
                        f"Would have added: {points_delta:,.1f} points\n"
                        f"Total would be: {new_amount:,.1f} points\n"
                        f"{self.claims.base_points:,.1f} base x {multiplier:g}x claim x {self.claims.server_multiplier:g}x server\n"
                        f"\u26a0\ufe0f No actual database changes made",
                        ephemeral=True
                    )
                else:
                    await interaction.followup.send(
                        f"\U0001f9ea **TEST MODE**: Claim confirmed (simulated)\n"
                        f"Would have received: {new_amount:,.1f} points and 1 win\n"
                        f"{self.claims.base_points:,.1f} base x {multiplier:g}x claim x {self.claims.server_multiplier:g}x server\n"
                        f"\u26a0\ufe0f No actual database changes made",
                        ephemeral=True
                    )
                
            except Exception:
                logger.exception("Test claim simulation failed for user %s", interaction.user.id)
                await interaction.followup.send("\u274c Could not simulate claim. This is test mode only.", ephemeral=True)


class TestWinLogClaimView(TestWinLogClaimActions, discord.ui.LayoutView):
    """Test mode Components V2 design"""
    pass


class TestLegacyWinLogClaimView(TestWinLogClaimActions, discord.ui.View):
    """Test mode Legacy embed design"""
    
    def rebuild(self):
        pages = self.claim_pages()
        self.page = min(self.page, len(pages) - 1)
        clan = display_text(self.clan_name)
        map_name = display_text(self.map_name)
        points = self.claims.base_points
        if self.is_contest:
            description = (
                f"[{clan}] won on {map_name} (Contest)\n"
                f"{self.player_count} players x2 = {points:g} points available to claim!"
            )
        else:
            description = f"[{clan}] won on {map_name}\n{points:g} points available to claim!"
        description += f"\n[{display_text(self.prev_points, 30)} -> {display_text(self.curr_points, 30)}]"
        description += f"\n\n\u26a0\ufe0f **TEST MODE**: Claims will NOT credit actual points or wins"
        
        self.embed = discord.Embed(
            title="\U0001f9ea Test Win Log" if not self.expired else "\U0001f9ea Test Win Log Expired",
            description=description, 
            colour=0xFFA500 if not self.expired else 0x808080,  # Orange for test
        )

        # Embed fields have a smaller limit than Components V2 text displays.
        chunk, chunks = [], []
        size = 0
        for line in pages[self.page].splitlines():
            if chunk and size + len(line) + 1 > 1000:
                chunks.append("\n".join(chunk))
                chunk, size = [], 0
            chunk.append(line)
            size += len(line) + 1
        if chunk:
            chunks.append("\n".join(chunk))
        for index, value in enumerate(chunks):
            self.embed.add_field(name="Claimed by" if index == 0 else "Claimed by (Cont.)", value=value, inline=False)
        self.embed.set_footer(text=(
            f"{self.server_name} \u2022 "
            + ("Test mode - expired" if self.expired else "TEST MODE: Click to simulate claims \u2022 No actual credits")
        ))

        self.clear_items()
        for button in self.claim_buttons():
            button.row = 0
            self.add_item(button)
        if len(pages) > 1:
            for button in self.page_buttons(len(pages)):
                button.row = 1
                self.add_item(button)
    
    def message_payload(self):
        return {"embed": self.embed, "view": self}
