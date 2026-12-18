"""The guild and channel rows registrations point at."""

from __future__ import annotations

from discord.models import DiscordChannel, DiscordGuild


def channel_row(
    guild_id: int, channel_id: int, name: str = ""
) -> DiscordChannel:
    """The channel's row, created without asking Discord."""
    guild, _ = DiscordGuild.objects.get_or_create(
        guild_id=guild_id,
        # Inactive until the guild sync sees the bot there.
        defaults={"name": str(guild_id), "is_active": False},
    )
    channel, _ = DiscordChannel.objects.get_or_create(
        channel_id=channel_id,
        defaults={
            "guild": guild,
            "name": name or str(channel_id),
            "channel_type": DiscordChannel.UNKNOWN,
        },
    )
    if name and channel.name == str(channel_id):
        channel.name = name
        channel.save(update_fields=["name"])
    return channel
