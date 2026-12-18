"""Copy the channel settings into registrations and boards.

Self-contained on purpose: migrations don't import app code. The columns and
the old board rows stay (the previous release still reads them), so there is
nothing to undo.
"""

from django.conf import settings
from django.db import migrations

SLOT_PURPOSES = {
    "schedule": "schedule",
    "fleets": "fleet_pings",
    "timers": "timerboard",
    "intel": "intel",
}
BOARD_PURPOSES = {"timers": "timerboard", "schedule": "schedule"}


def copy(apps, schema_editor):
    guild_model = apps.get_model("discord", "DiscordGuild")
    channel_model = apps.get_model("discord", "DiscordChannel")
    subscription = apps.get_model("discord", "DiscordChannelSubscription")
    board_model = apps.get_model("discord", "DiscordBoard")

    def register(
        guild_id, channel_id, purpose, owner, campaign=None, link=None
    ):
        guild, _ = guild_model.objects.get_or_create(
            guild_id=guild_id,
            defaults={"name": str(guild_id), "is_active": False},
        )
        channel, _ = channel_model.objects.get_or_create(
            channel_id=channel_id,
            defaults={
                "guild": guild,
                "name": str(channel_id),
                "channel_type": "unknown",
            },
        )
        # The model's build_key(), which historical models don't have.
        parts = (
            channel.pk,
            purpose,
            owner,
            None,
            campaign.pk if campaign else None,
            link.pk if link else None,
            None,
        )
        key = ":".join("" if part is None else str(part) for part in parts)
        subscription.objects.get_or_create(
            key=key,
            defaults={
                "channel": channel,
                "purpose": purpose,
                "owner": owner,
                "campaign": campaign,
                "campaign_link": link,
                "registered_by_id": link.linked_by_id if link else None,
            },
        )

    home = int(getattr(settings, "DISCORD_GUILD_ID", 0) or 0)
    schedule = int(
        getattr(settings, "DISCORD_FLEET_SCHEDULE_CHANNEL_ID", 0) or 0
    )
    if home and schedule:
        register(home, schedule, "schedule", "alliance")

    for campaign in apps.get_model("campaigns", "Campaign").objects.all():
        guild_id = campaign.coordination_guild_id or home
        for slot, purpose in SLOT_PURPOSES.items():
            channel_id = getattr(campaign, f"coordination_{slot}_channel_id")
            if channel_id and guild_id:
                register(
                    guild_id,
                    channel_id,
                    purpose,
                    "campaign_coordination",
                    campaign,
                )

    links = apps.get_model("campaigns", "CampaignDiscordLink").objects
    for link in links.select_related("campaign"):
        for slot, purpose in SLOT_PURPOSES.items():
            channel_id = getattr(link, f"{slot}_channel_id")
            if channel_id:
                register(
                    link.guild_id,
                    channel_id,
                    purpose,
                    "campaign_ally",
                    link.campaign,
                    link,
                )

    old_boards = apps.get_model("campaigns", "CampaignDiscordBoard").objects
    # Oldest first: the newest message is the one kept.
    for old in old_boards.order_by("updated_at", "id"):
        board, _ = board_model.objects.get_or_create(
            channel_id=old.channel_id, purpose=BOARD_PURPOSES[old.kind]
        )
        if not old.message_id:
            continue
        if board.message_id:
            board.extra_message_ids = [
                *board.extra_message_ids,
                board.message_id,
            ]
        board.message_id = old.message_id
        board.save()


class Migration(migrations.Migration):

    dependencies = [
        ("discord", "0032_channel_subscriptions"),
        ("campaigns", "0053_campaign_phases_notice"),
    ]

    operations = [migrations.RunPython(copy, migrations.RunPython.noop)]
