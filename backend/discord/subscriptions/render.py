"""Build a channel's message from everything its registrations match."""

from __future__ import annotations

from django.conf import settings

from discord.subscriptions.registry import provider_for
from discord.subscriptions.router import items_for, registrations


def render(channel_id: int, purpose: str) -> dict | None:
    """The message payload, or None when no registration may receive
    anything for this purpose."""
    rows = registrations(channel_id, purpose)
    if not rows:
        return None
    provider = provider_for(purpose)
    rows = [row for row in rows if provider.entitled(row, purpose)]
    if not rows:
        return None
    home = rows[0].channel.guild.guild_id == int(
        getattr(settings, "DISCORD_GUILD_ID", 0) or 0
    )
    return provider.render(items_for(channel_id, purpose), rows, home)
