"""Which items a channel gets for a purpose.

A channel may hold several registrations; it gets the union of what each
matches, each item once, carried by the highest owner that matched it.
"""

from __future__ import annotations

from dataclasses import dataclass

from discord.models import DiscordChannelSubscription as Subscription
from discord.subscriptions.registry import provider_for

# Highest first: whose payload and links win on a shared channel.
PRECEDENCE = (
    Subscription.Owner.ALLIANCE,
    Subscription.Owner.COORDINATION,
    Subscription.Owner.CORPORATION,
    Subscription.Owner.ALLY,
)


@dataclass(frozen=True)
class Item:
    key: int
    obj: object
    subscription: Subscription


def registrations(channel_id: int, purpose: str) -> list[Subscription]:
    """The channel's registrations that are not paused, highest owner first."""
    rows = Subscription.objects.filter(
        channel__channel_id=channel_id,
        purpose=purpose,
        paused_at__isnull=True,
    ).select_related(
        "channel__guild",
        "campaign",
        "campaign_link__linked_by",
        "corporation__alliance",
        "corporation__faction",
    )
    return sorted(rows, key=lambda row: PRECEDENCE.index(row.owner))


def items_for(channel_id: int, purpose: str) -> list[Item]:
    rows = registrations(channel_id, purpose)
    if not rows:
        return []
    provider = provider_for(purpose)
    found = []
    for obj in provider.candidates(purpose, rows):
        for row in rows:
            if provider.matches(row, obj, purpose):
                found.append(Item(key=obj.pk, obj=obj, subscription=row))
                break
    return found
