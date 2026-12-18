"""One start ping per channel per fleet."""

from __future__ import annotations

from discord.models import (
    DiscordChannelSubscription as Subscription,
    DiscordFleetPing,
)
from discord.subscriptions.router import PRECEDENCE


def claim_ping(fleet_id: int, channel_id: int) -> bool:
    """True the first time this fleet is about to ping this channel. A
    restart or a second matching registration gets False."""
    _, created = DiscordFleetPing.objects.get_or_create(
        fleet_id=fleet_id, channel_id=channel_id
    )
    return created


def unpaused(purpose: str, **filters) -> list[Subscription]:
    """Every channel's registrations for ``purpose``, highest owner first."""
    rows = Subscription.objects.filter(
        purpose=purpose, paused_at__isnull=True, **filters
    ).select_related(
        "channel__guild",
        "campaign",
        "campaign_link__linked_by",
        "corporation__alliance",
        "corporation__faction",
    )
    return sorted(rows, key=lambda row: (PRECEDENCE.index(row.owner), row.pk))
