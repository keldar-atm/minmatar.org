"""Campaign channel columns are mirrored into channel registrations."""

from django.test import TestCase, override_settings

from campaigns.models import CampaignDiscordLink
from campaigns.services.discord_mirror import mirror_campaign
from campaigns.tests.helpers import make_campaign
from discord.models import (
    DiscordChannel,
    DiscordChannelSubscription as Subscription,
    DiscordGuild,
)


def registrations():
    return sorted(
        Subscription.objects.values_list(
            "channel__channel_id", "purpose", "owner"
        )
    )


@override_settings(DISCORD_GUILD_ID=1)
class MirrorCampaignTestCase(TestCase):
    def setUp(self):
        # The data migration seeds the alliance row from settings.
        Subscription.objects.all().delete()
        self.campaign = make_campaign()
        self.campaign.coordination_timers_channel_id = 10
        self.campaign.coordination_fleets_channel_id = 11
        self.campaign.coordination_intel_channel_id = 12
        self.campaign.coordination_schedule_channel_id = 13
        self.campaign.save()
        self.link = CampaignDiscordLink.objects.create(
            campaign=self.campaign, guild_id=2, schedule_channel_id=20
        )

    def test_every_column_becomes_one_registration(self):
        mirror_campaign(self.campaign)
        self.assertEqual(
            registrations(),
            [
                (10, "timerboard", "campaign_coordination"),
                (11, "fleet_pings", "campaign_coordination"),
                (12, "intel", "campaign_coordination"),
                (13, "schedule", "campaign_coordination"),
                (20, "schedule", "campaign_ally"),
            ],
        )

    def test_creates_channel_and_guild_rows_without_discord(self):
        mirror_campaign(self.campaign)
        channel = DiscordChannel.objects.get(channel_id=20)
        self.assertEqual(channel.guild.guild_id, 2)
        self.assertEqual(channel.channel_type, DiscordChannel.UNKNOWN)
        # A server the guild sync never saw is not offered in pickers.
        self.assertFalse(DiscordGuild.objects.get(guild_id=2).is_active)

    def test_running_twice_keeps_the_rows_and_their_errors(self):
        mirror_campaign(self.campaign)
        Subscription.objects.filter(channel__channel_id=20).update(
            last_error="Missing access"
        )
        before = set(Subscription.objects.values_list("id", flat=True))
        mirror_campaign(self.campaign)
        self.assertEqual(
            set(Subscription.objects.values_list("id", flat=True)), before
        )
        self.assertEqual(
            Subscription.objects.get(channel__channel_id=20).last_error,
            "Missing access",
        )

    def test_clearing_a_column_removes_its_registration(self):
        mirror_campaign(self.campaign)
        self.campaign.coordination_intel_channel_id = None
        self.campaign.save()
        self.link.schedule_channel_id = 21
        self.link.save()
        mirror_campaign(self.campaign)
        self.assertEqual(
            registrations(),
            [
                (10, "timerboard", "campaign_coordination"),
                (11, "fleet_pings", "campaign_coordination"),
                (13, "schedule", "campaign_coordination"),
                (21, "schedule", "campaign_ally"),
            ],
        )

    def test_leaves_other_owners_alone(self):
        guild = DiscordGuild.objects.create(guild_id=9, name="Alliance")
        channel = DiscordChannel.objects.create(
            channel_id=99, guild=guild, name="schedule", channel_type="text"
        )
        Subscription.objects.create(
            channel=channel, purpose="schedule", owner="alliance"
        )
        mirror_campaign(self.campaign)
        self.assertIn((99, "schedule", "alliance"), registrations())

    def test_the_same_registration_cannot_exist_twice(self):
        mirror_campaign(self.campaign)
        first = Subscription.objects.first()
        with self.assertRaises(Exception):
            Subscription.objects.create(
                channel=first.channel,
                purpose=first.purpose,
                owner=first.owner,
                campaign=first.campaign,
                campaign_link=first.campaign_link,
            )
