"""Current-state membership checks shared by cult commands and buttons."""
import asyncio
from dataclasses import dataclass
from datetime import datetime, timezone
import logging

from bson import ObjectId
from bson.errors import InvalidId
import discord


logger = logging.getLogger("TerritorialBot")


class CultError(Exception):
    pass


@dataclass
class CultResult:
    title: str
    description: str
    cult: dict
    member: object = None
    role_note: str = ""


class CultMembership:
    def __init__(self, bot):
        self.bot = bot
        self.locks = {}

    def lock(self, guild_id):
        return self.locks.setdefault(guild_id, asyncio.Lock())

    async def change_roles(self, guild, member, cult, *, joining=False, owner=False):
        if member is None:
            return ""
        keys = ["member_role_id"] if joining else ["member_role_id", "officer_role_id"]
        if owner:
            keys.append("leader_role_id")
        roles = []
        for key in keys:
            role = guild.get_role(cult.get(key)) if cult.get(key) else None
            if role and role not in roles and ((role not in member.roles) if joining else (role in member.roles)):
                roles.append(role)
        if not roles:
            return ""
        try:
            action = member.add_roles if joining else member.remove_roles
            await action(*roles, reason=f"Cult membership: {cult['cult_name']}")
        except discord.HTTPException:
            logger.warning("Could not update cult roles for user %s in guild %s", member.id, guild.id)
            return "Membership was saved, but I could not update the Discord roles. Ask an administrator to check my role permissions and hierarchy."
        return ""

    async def join(self, guild, member, *, cult_id=None, cult_name=None):
        async with self.lock(guild.id):
            query = {"guild_id": guild.id, "active": True}
            if cult_id is not None:
                try:
                    query["_id"] = ObjectId(str(cult_id))
                except InvalidId:
                    raise CultError("This cult is no longer available.")
            else:
                query["cult_name"] = cult_name
            cult = await self.bot.db.cults.find_one(query)
            if cult is None:
                raise CultError("This cult is no longer available in this server. Refresh the cult list to see current cults.")
            existing = await self.bot.db.cults.find_one({
                "guild_id": guild.id, "active": True, "members": member.id,
            })
            if existing:
                raise CultError("You already belong to a cult. Leave it before joining another one.")
            result = await self.bot.db.cults.update_one(
                {"_id": cult["_id"], "guild_id": guild.id, "active": True},
                {"$addToSet": {"members": member.id}},
            )
            if not result.modified_count:
                raise CultError("The cult changed while you were joining. Refresh the list and try again.")
            note = await self.change_roles(guild, member, cult, joining=True)
            return CultResult("Cult joined", "You are now a member of this cult.", cult, member, note)

    async def leave(self, guild, member):
        async with self.lock(guild.id):
            cult = await self.bot.db.cults.find_one({
                "guild_id": guild.id, "active": True, "members": member.id,
            })
            if cult is None:
                raise CultError("You do not belong to a cult in this server.")
            if cult["cult_leader_id"] == member.id:
                raise CultError("Cult owners cannot leave. Remove the other members, then use /delete_cult.")
            result = await self.bot.db.cults.update_one({
                "_id": cult["_id"], "guild_id": guild.id, "active": True,
                "cult_leader_id": {"$ne": member.id}, "members": member.id,
            }, {"$pull": {"members": member.id}})
            if not result.modified_count:
                raise CultError("Your cult membership changed. Please try again.")
            note = await self.change_roles(guild, member, cult)
            return CultResult("Cult left", "You have left this cult.", cult, member, note)

    async def remove(self, guild, owner, *, member_id):
        async with self.lock(guild.id):
            cult = await self.bot.db.cults.find_one({
                "guild_id": guild.id, "active": True, "cult_leader_id": owner.id,
            })
            if cult is None:
                raise CultError("Only the cult owner can remove its members.")
            if member_id == owner.id:
                raise CultError("You cannot kick yourself. Remove the other members, then use /delete_cult.")
            if member_id not in cult["members"]:
                raise CultError("That user is not a member of your cult.")
            result = await self.bot.db.cults.update_one({
                "_id": cult["_id"], "guild_id": guild.id, "active": True,
                "cult_leader_id": owner.id, "members": member_id,
            }, {"$pull": {"members": member_id}})
            if not result.modified_count:
                raise CultError("The cult membership or owner changed. Please try again.")
            member = guild.get_member(member_id)
            if member is None:
                try:
                    member = await guild.fetch_member(member_id)
                except discord.NotFound:
                    member = None
                except discord.HTTPException:
                    return CultResult(
                        "Member removed", f"<@{member_id}> has been removed from your cult.", cult,
                        role_note="Membership was saved, but I could not check this user's Discord roles.",
                    )
            note = await self.change_roles(guild, member, cult)
            return CultResult("Member removed", f"<@{member_id}> has been removed from your cult.", cult, member, note)

    async def delete(self, guild, owner):
        async with self.lock(guild.id):
            timestamp = datetime.now(timezone.utc)

            async def delete_empty_cult(session):
                cult = await self.bot.db.cults.find_one({
                    "guild_id": guild.id, "active": True, "cult_leader_id": owner.id,
                }, session=session)
                if cult is None:
                    raise CultError("Only the cult owner can delete the cult.")
                others = set(cult.get("members", [])) - {owner.id}
                if others:
                    raise CultError(
                        f"Remove all {len(others)} other member(s) before deleting your cult. "
                        "Use /remove_member. For someone who left the server, use its member_id option."
                    )
                # Check emptiness again as part of the write. A concurrent join
                # must never be lost when the cult is deleted.
                result = await self.bot.db.cults.update_one({
                    "_id": cult["_id"], "guild_id": guild.id, "active": True,
                    "cult_leader_id": owner.id,
                    "members": {"$not": {"$elemMatch": {"$ne": owner.id}}},
                }, {"$set": {
                    "active": False, "members": [], "deleted_by": owner.id, "deleted_at": timestamp,
                }}, session=session)
                if not result.modified_count:
                    raise CultError("The cult changed while it was being deleted. Check its members and try again.")

                cult_id = str(cult["_id"])
                await self.bot.db.cult_wars.update_many({
                    "guild_id": guild.id, "active": True,
                    "$or": [{"attacker_cult_id": cult_id}, {"defender_cult_id": cult_id}],
                }, {"$set": {
                    "active": False, "ended_at": timestamp, "ended_by": owner.id,
                    "cancelled": True, "end_reason": "cult_deleted",
                }}, session=session)
                await self.bot.db.cult_alliances.update_many({
                    "guild_id": guild.id, "active": True,
                    "$or": [{"cult1_id": cult_id}, {"cult2_id": cult_id}],
                }, {"$set": {
                    "active": False, "ended_at": timestamp, "ended_by": owner.id, "end_reason": "cult_deleted",
                }}, session=session)
                return cult

            async with await self.bot.mongodb_client.start_session() as session:
                cult = await session.with_transaction(delete_empty_cult)
            note = await self.change_roles(guild, owner, cult, owner=True)
            return CultResult("Cult deleted", "Your cult has been deleted from this server.", cult, owner, note)


def cult_membership(bot):
    if not hasattr(bot, "cult_membership_service"):
        bot.cult_membership_service = CultMembership(bot)
    return bot.cult_membership_service
