"""Mirror a campaign's channel columns into channel registrations.

The columns on ``Campaign`` and ``CampaignDiscordLink`` are still what the
screens write (so rolling a release back keeps working); the router reads
``DiscordChannelSubscription``. Rows are kept in place, so their last post
and last error survive.
"""

from __future__ import annotations

from django.conf import settings
from django.db import transaction

from campaigns.models import Campaign
from discord.models import (
    DiscordChannelSubscription as Subscription,
)
from discord.subscriptions.channels import channel_row

# Column slot (<slot>_channel_id) to registration purpose.
SLOT_PURPOSES = {
    "schedule": Subscription.Purpose.SCHEDULE,
    "fleets": Subscription.Purpose.FLEET_PINGS,
    "timers": Subscription.Purpose.TIMERBOARD,
    "intel": Subscription.Purpose.INTEL,
}


@transaction.atomic
def mirror_campaign(campaign: Campaign, user=None) -> None:
    """Make the campaign's registrations equal to its columns and links.
    ``user`` is who just picked the campaign's own channels."""
    wanted: list[Subscription] = []
    our_guild = campaign.coordination_guild_id or int(
        settings.DISCORD_GUILD_ID or 0
    )
    for slot, purpose in SLOT_PURPOSES.items():
        channel_id = getattr(campaign, f"coordination_{slot}_channel_id")
        if channel_id and our_guild:
            wanted.append(
                Subscription(
                    channel=channel_row(our_guild, channel_id),
                    purpose=purpose,
                    owner=Subscription.Owner.COORDINATION,
                    campaign=campaign,
                    registered_by=user,
                )
            )
    for link in campaign.discord_links.all():
        for slot, purpose in SLOT_PURPOSES.items():
            channel_id = getattr(link, f"{slot}_channel_id")
            if channel_id:
                wanted.append(
                    Subscription(
                        channel=channel_row(link.guild_id, channel_id),
                        purpose=purpose,
                        owner=Subscription.Owner.ALLY,
                        campaign=campaign,
                        campaign_link=link,
                        registered_by=link.linked_by,
                    )
                )

    existing = {
        row.key: row
        for row in Subscription.objects.filter(
            campaign=campaign,
            owner__in=(
                Subscription.Owner.COORDINATION,
                Subscription.Owner.ALLY,
            ),
        )
    }
    keys = set()
    for row in wanted:
        key = row.build_key()
        keys.add(key)
        if key not in existing:
            row.save()
        elif (
            row.registered_by
            and existing[key].registered_by != row.registered_by
        ):
            # Someone took the link over.
            existing[key].registered_by = row.registered_by
            existing[key].save(update_fields=["registered_by"])
    Subscription.objects.filter(
        id__in=[row.id for key, row in existing.items() if key not in keys]
    ).delete()
