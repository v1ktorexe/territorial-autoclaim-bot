"""Atomic, reversible awards for a single clan victory."""
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from hashlib import sha256
import math
from typing import Optional
from uuid import uuid4


@dataclass
class ClaimChange:
    claim: Optional[dict]
    reason: str
    points_delta: float = 0.0
    wins_delta: int = 0


class WinLogClaims:
    def __init__(self, bot, guild_id, log_id, base_points, server_multiplier):
        self.bot = bot
        self.guild_id = guild_id
        self.log_id = log_id
        self.base_points = float(base_points)
        self.server_multiplier = float(server_multiplier)
        if not all(math.isfinite(value) and value > 0 for value in (self.base_points, self.server_multiplier)):
            raise ValueError("Win-log points and multiplier must be positive finite numbers")
        self.log_key = sha256(log_id.encode("utf-8")).hexdigest()

    async def change(self, user_id, multiplier, *, accounts=(), automatic=False):
        """Commit claim state, points, and wins together, or leave all unchanged.

        None unclaims an award. Upgrades use the original multiplier and cult
        attribution, adding only the difference in points and no extra win.
        """
        if multiplier is not None and multiplier not in (0.7, 1.0, 1.3, 1.5):
            raise ValueError("Unsupported claim multiplier")
        if self.bot.db is None or self.bot.mongodb_client is None:
            raise RuntimeError("Database is unavailable")

        guild = self.bot.get_guild(self.guild_id)
        if guild is None:
            raise RuntimeError("Server is unavailable")
        member = guild.get_member(user_id)
        if member is None and multiplier is not None:
            member = await guild.fetch_member(user_id)

        claim_id = f"{self.guild_id}:{self.log_key}:{user_id}"
        operation_id = uuid4().hex
        timestamp = datetime.now(timezone.utc)
        db = self.bot.db

        async def apply(session):
            saved = await db.winlog_claims.find_one({"_id": claim_id}, session=session)
            previous = saved if saved and saved["active"] else None

            # A replay of auto-credit must also respect an intentional unclaim.
            if automatic and saved is not None:
                return ClaimChange(previous, "already_claimed" if previous else "not_claimed")
            if multiplier is None and previous is None:
                return ClaimChange(None, "not_claimed")
            if previous and multiplier is not None and multiplier <= previous["claim_multiplier"]:
                return ClaimChange(previous, "already_claimed")

            if previous:
                metadata = {key: previous[key] for key in (
                    "user_id", "user_name", "guild_id", "guild_name", "cult_id", "cult_name",
                )}
                base_points = previous["base_amount"]
                server_multiplier = previous["server_multiplier"]
            else:
                cult = await db.cults.find_one({
                    "guild_id": self.guild_id, "members": user_id, "active": True,
                }, session=session)
                metadata = {
                    "user_id": user_id,
                    "user_name": str(member),
                    "guild_id": self.guild_id,
                    "guild_name": guild.name,
                    "cult_id": str(cult["_id"]) if cult else None,
                    "cult_name": cult["cult_name"] if cult else None,
                }
                base_points = self.base_points
                server_multiplier = self.server_multiplier

            old_amount = Decimal(str(previous["amount"])) if previous else Decimal(0)
            new_amount = (
                Decimal(str(base_points)) * Decimal(str(server_multiplier)) * Decimal(str(multiplier))
                if multiplier is not None else Decimal(0)
            )
            points_delta = float(new_amount - old_amount)
            wins_delta = int(multiplier is not None) - int(previous is not None)
            reason = "unclaimed" if multiplier is None else "upgraded" if previous else "claimed"
            transaction_type = {
                "claimed": "winlog_auto" if automatic else "winlog_claim",
                "upgraded": "winlog_upgrade",
                "unclaimed": "winlog_unclaim",
            }[reason]
            transaction = {
                **metadata,
                "log_id": self.log_id,
                "claim_id": claim_id,
                "type": transaction_type,
                "timestamp": timestamp,
            }
            if points_delta:
                await db.points.insert_one({
                    **transaction,
                    "_id": f"{operation_id}:points",
                    "amount": points_delta,
                    "base_amount": float(Decimal(str(base_points)) * (
                        Decimal(str(multiplier or 0)) - Decimal(str(previous["claim_multiplier"] if previous else 0))
                    )),
                    "claim_multiplier": multiplier if multiplier is not None else previous["claim_multiplier"],
                    "server_multiplier": server_multiplier,
                }, session=session)
            if wins_delta:
                await db.wins.insert_one({
                    **transaction, "_id": f"{operation_id}:wins", "amount": wins_delta,
                }, session=session)

            claim = {
                **metadata,
                "_id": claim_id,
                "log_id": self.log_id,
                "base_amount": base_points,
                "amount": float(new_amount),
                "claim_multiplier": multiplier,
                "server_multiplier": server_multiplier,
                "account_names": list(dict.fromkeys(accounts)) or (saved or {}).get("account_names", []),
                "active": multiplier is not None,
                "timestamp": timestamp,
            }
            await db.winlog_claims.replace_one({"_id": claim_id}, claim, upsert=True, session=session)
            return ClaimChange(claim if claim["active"] else None, reason, points_delta, wins_delta)

        async with await self.bot.mongodb_client.start_session() as session:
            return await session.with_transaction(apply)
