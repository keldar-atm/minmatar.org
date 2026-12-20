"""Copy the ``receive_*`` switches on a Discord channel into forwarding rules.

The switches stay what people edit until the columns can go, as for the
channels in ``discord.forwarding.mirror``.
"""

from __future__ import annotations

from django.db.models import Q

from discord.forwarding.matching import Event, Owner
from discord.models import DiscordChannel, DiscordChannelForwardingRule

SWITCH_EVENTS = {
    "receive_capital_pings": Event.CAPITAL_PING,
    "receive_amarr_fleet_pings": Event.AMARR_FLEET_PING,
    "receive_lp_buyback": Event.LP_BUYBACK,
    "receive_buyback": Event.BUYBACK,
    "receive_lp_conversion_alerts": Event.LP_CONVERSION_ALERT,
    "receive_recruiter_alerts": Event.RECRUITER_ALERT,
}


def sync_channel(channel: DiscordChannel) -> None:
    rules = DiscordChannelForwardingRule.objects.filter(
        channel=channel,
        owner=Owner.ALLIANCE,
        event__in=SWITCH_EVENTS.values(),
    )
    ruled = set(rules.values_list("event", flat=True))
    for switch, event in SWITCH_EVENTS.items():
        wanted = getattr(channel, switch)
        if wanted and event not in ruled:
            # Moves the rule when only one channel may have the event.
            DiscordChannelForwardingRule.register(
                channel=channel, event=event, owner=Owner.ALLIANCE
            )
        elif not wanted and event in ruled:
            rules.filter(event=event).delete()


def sync_all() -> None:
    """Catch edits that skipped the save signal: the previous release during
    a deploy or a rollback."""
    switched = Q(
        forwarding_rules__owner=Owner.ALLIANCE,
        forwarding_rules__event__in=SWITCH_EVENTS.values(),
    )
    for switch in SWITCH_EVENTS:
        switched |= Q(**{switch: True})
    for channel in DiscordChannel.objects.filter(switched).distinct():
        sync_channel(channel)
