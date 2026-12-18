"""Send a fleet's start ping everywhere it belongs, once per channel.

The audience or tribe group channel and the corporation follows keep their
own editors; the rest are channel registrations
(``discord.subscriptions``). On a shared channel the alliance's payload
wins, then the campaign's own server, then a corporation, then an ally.
"""

from __future__ import annotations

from campaigns.services import discord_posts
from discord.models import DiscordChannelSubscription as Subscription
from discord import outbox
from discord.subscriptions.pings import claim_ping, unpaused
from discord.subscriptions.registry import provider_for
from tribes.helpers.fleet_post_destinations import (
    Destination,
    send_group_post,
)

OWNER = Subscription.Owner


def ping_registrations(fleet, *owners) -> list[Subscription]:
    """The registrations of these owners whose channel this fleet pings."""
    provider = provider_for(Subscription.Purpose.FLEET_PINGS)
    return [
        row
        for row in unpaused(
            Subscription.Purpose.FLEET_PINGS, owner__in=owners
        )
        if provider.matches(row, fleet, Subscription.Purpose.FLEET_PINGS)
    ]


def send_fleet_pings(fleet, *, shared: bool, queue=None) -> None:
    """``shared`` includes the alliance and corporation channels; without it
    only the campaign's own and linked servers are pinged (a fleet set
    active without a start ping, such as start-now)."""
    if fleet.invite_only or fleet.status == "cancelled":
        return
    queue = queue or outbox.queue_channel_message
    context = f"fleet {fleet.id} start ping"

    def send(channel_id, payload, context=context):
        if claim_ping(fleet.id, channel_id):
            queue(channel_id, payload=payload, context=context)

    def send_rows(owner, payload_for):
        for row in ping_registrations(fleet, owner):
            send(row.channel.channel_id, payload_for(row))

    ping = fleet.start_ping() if shared else None
    if ping and fleet.host_group_id:
        send_group_post(
            fleet.host_group,
            "start_ping",
            ping.payload,
            context,
            queue=send,
            to_follows=False,
        )
    elif ping and ping.channel_id:
        send(ping.channel_id, ping.payload)
    if ping:
        send_rows(OWNER.ALLIANCE, lambda row: ping.payload)

    if fleet.campaign_id:
        send_rows(
            OWNER.COORDINATION,
            lambda row: discord_posts.fleet_ping(fleet, relay=False),
        )
    # A members-only group fleet stays in the group.
    if ping and fleet.host_group_id and fleet.open_to_alliance:
        send_group_post(
            fleet.host_group,
            "start_ping",
            ping.payload,
            context,
            to_group=False,
            claim=lambda channel_id: claim_ping(fleet.id, channel_id),
        )
    if ping:
        send_rows(
            OWNER.CORPORATION,
            lambda row: Destination(row.channel.channel_id, follow_id=0).apply(
                ping.payload, "start_ping"
            ),
        )
    if fleet.campaign_id:
        send_rows(
            OWNER.ALLY,
            lambda row: discord_posts.fleet_ping(fleet, relay=True),
        )


def registered_corporations(fleet) -> set[str]:
    """Corporations whose registration this fleet's start ping reaches, for
    the form's preview."""
    return {
        row.corporation.name
        for row in ping_registrations(fleet, OWNER.CORPORATION)
    }


def has_registered_channel(fleet) -> bool:
    return bool(ping_registrations(fleet, *OWNER.values))
