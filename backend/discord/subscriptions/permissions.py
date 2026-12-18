"""What a member can do in a channel, and whether the bot can post there."""

from __future__ import annotations

import logging

from discord.client import DiscordClient

logger = logging.getLogger(__name__)

ADMINISTRATOR = 1 << 3
VIEW_CHANNEL = 1 << 10
SEND_MESSAGES = 1 << 11
ALL_PERMISSIONS = (1 << 53) - 1
MEMBER_OVERWRITE = 1
# Text and announcement channels.
TEXT_CHANNEL_TYPES = (0, 5)


def channel_permissions(
    *,
    guild_id: int,
    user_id: int,
    roles: list[dict],
    member_role_ids: list,
    overwrites: list[dict],
    owner_id: int | None = None,
) -> int:
    """A member's permissions in a channel, the way Discord computes them:
    the server owner and Administrator get everything; otherwise @everyone
    and the member's roles, then the channel's @everyone, role (allow beats
    deny) and member overwrites."""
    if owner_id is not None and user_id == owner_id:
        return ALL_PERMISSIONS
    by_id = {int(role["id"]): int(role["permissions"]) for role in roles}
    member_roles = {int(role_id) for role_id in member_role_ids}
    perms = by_id.get(guild_id, 0)
    for role_id in member_roles:
        perms |= by_id.get(role_id, 0)
    if perms & ADMINISTRATOR:
        return ALL_PERMISSIONS
    by_target = {int(o["id"]): o for o in overwrites}

    def apply(allow: int, deny: int) -> None:
        nonlocal perms
        perms = (perms & ~deny) | allow

    everyone = by_target.get(guild_id)
    if everyone:
        apply(int(everyone["allow"]), int(everyone["deny"]))
    allow = deny = 0
    for role_id in member_roles:
        overwrite = by_target.get(role_id)
        if overwrite and overwrite.get("type") != MEMBER_OVERWRITE:
            allow |= int(overwrite["allow"])
            deny |= int(overwrite["deny"])
    apply(allow, deny)
    member = by_target.get(user_id)
    if member and member.get("type") == MEMBER_OVERWRITE:
        apply(int(member["allow"]), int(member["deny"]))
    return perms


def post_problem(guild_id: int, channel_id: int) -> str | None:
    """Why the bot could not post in the channel, or None when it can.
    Asked when a channel is picked, so it is never saved silently."""
    try:
        client = DiscordClient(guild_id=guild_id)
        channel = next(
            (
                row
                for row in client.get_guild_channels_raw(guild_id)
                if int(row["id"]) == channel_id
                and row.get("type") in TEXT_CHANNEL_TYPES
            ),
            None,
        )
        if channel is None:
            return "That channel is not in the server."
        bot_id = int(client.get_current_user()["id"])
        member = client.get_guild_member_raw(guild_id, bot_id)
        perms = channel_permissions(
            guild_id=guild_id,
            user_id=bot_id,
            roles=client.get_roles(),
            member_role_ids=member.get("roles", []),
            overwrites=channel.get("permission_overwrites") or [],
        )
    except Exception:  # pylint: disable=broad-exception-caught
        logger.warning(
            "Could not read channel %s in server %s",
            channel_id,
            guild_id,
            exc_info=True,
        )
        return "Discord did not answer, so the channel was not saved."
    if not perms & VIEW_CHANNEL or not perms & SEND_MESSAGES:
        return f"The bot can't see or post in #{channel.get('name', '')}."
    return None
