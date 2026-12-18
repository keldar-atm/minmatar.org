"""Who is listed what: table A of #3556, as the plan's decisions amend it."""

from datetime import timedelta

from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.utils import timezone

from campaigns.models import CampaignDiscordLink, CampaignStatus
from campaigns.tests.helpers import make_campaign
from discord.models import (
    DiscordChannel,
    DiscordChannelSubscription as Subscription,
    DiscordGuild,
)
from discord.subscriptions.router import items_for
from eveonline.models import (
    EveAlliance,
    EveCharacter,
    EveCorporation,
    EvePlayer,
)
from fleets.models import EveFleet, EveFleetAudience
from tribes.models import Tribe, TribeGroup, TribeGroupCorporationFollow

ALLIANCE, ALLY_CORP, ASSOCIATE, PUBLIC, COORDINATION, ALLY = (
    100,
    200,
    300,
    400,
    500,
    600,
)
EVERY_CHANNEL = (ALLIANCE, ALLY_CORP, ASSOCIATE, PUBLIC, COORDINATION, ALLY)
FLEET_ALLIANCE_ID = 99011978
ASSOCIATES_ALLIANCE_ID = 99012009


@override_settings(DISCORD_GUILD_ID=1)
class SubscriptionSetup(TestCase):
    """One channel per owner; no tests of its own."""

    def setUp(self):
        Subscription.objects.all().delete()
        self.guild = DiscordGuild.objects.create(guild_id=2, name="Server")
        self.manager = User.objects.create(
            username="manager", is_superuser=True
        )
        self.outsider = User.objects.create(username="outsider")
        self.fleet_alliance = EveAlliance.objects.create(
            alliance_id=FLEET_ALLIANCE_ID, name="Fleet"
        )
        self.associates = EveAlliance.objects.create(
            alliance_id=ASSOCIATES_ALLIANCE_ID, name="Associates"
        )
        self.corporation = self._corporation(1001, self.fleet_alliance)
        self.associate = self._corporation(1002, self.associates)
        self.public = self._corporation(1003, None)
        self.campaign = make_campaign(coordinator_scopes=["fleets", "timers"])
        self.link = CampaignDiscordLink.objects.create(
            campaign=self.campaign, guild_id=3, linked_by=self.manager
        )
        self.alliance_sub = self._register(ALLIANCE, "alliance")
        self.corporation_sub = self._register(
            ALLY_CORP, "corporation", corporation=self.corporation
        )
        self._register(ASSOCIATE, "corporation", corporation=self.associate)
        self._register(PUBLIC, "corporation", corporation=self.public)
        self._register(
            COORDINATION, "campaign_coordination", campaign=self.campaign
        )
        self.ally_sub = self._register(
            ALLY,
            "campaign_ally",
            campaign=self.campaign,
            campaign_link=self.link,
        )
        self.shown = EveFleetAudience.objects.create(
            name="Alliance", add_to_schedule=True
        )
        self.unshown = EveFleetAudience.objects.create(
            name="Quiet", add_to_schedule=False
        )
        tribe = Tribe.objects.create(name="Industry", slug="industry")
        self.group = TribeGroup.objects.create(tribe=tribe, name="Mining")
        TribeGroupCorporationFollow.objects.create(
            tribe_group=self.group,
            corporation=self.associate,
            channel_id=999,
            status=TribeGroupCorporationFollow.STATUS_APPROVED,
        )

    def _corporation(self, corporation_id, alliance):
        return EveCorporation.objects.create(
            corporation_id=corporation_id,
            name=str(corporation_id),
            alliance=alliance,
            discord_guild=self.guild,
            discord_bot_status=EveCorporation.DISCORD_BOT_OK,
        )

    def _register(self, channel_id, owner, purpose="schedule", **target):
        channel, _ = DiscordChannel.objects.get_or_create(
            channel_id=channel_id,
            defaults={
                "guild": self.guild,
                "name": str(channel_id),
                "channel_type": "text",
            },
        )
        return Subscription.objects.create(
            channel=channel, owner=owner, purpose=purpose, **target
        )

    def _fleet(self, **fields):
        defaults = {
            "type": "strategic",
            "created_by": self.manager,
            "start_time": timezone.now() + timedelta(hours=2),
            "audience": self.shown,
        }
        defaults.update(fields)
        return EveFleet.objects.create(**defaults)

    def _group_fleet(self, **fields):
        defaults = {
            "audience": None,
            "host_group": self.group,
            "open_to_alliance": True,
            "on_schedule": True,
        }
        defaults.update(fields)
        return self._fleet(**defaults)

    def _listed(self, fleet, purpose="schedule"):
        return {
            channel
            for channel in EVERY_CHANNEL
            if any(
                item.key == fleet.id for item in items_for(channel, purpose)
            )
        }


@override_settings(DISCORD_GUILD_ID=1)
class ScheduleMatrixTestCase(SubscriptionSetup):
    # --- Table A ---------------------------------------------------------

    def test_alliance_fleet_on_the_schedule(self):
        self.assertEqual(self._listed(self._fleet()), {ALLIANCE, ALLY_CORP})

    def test_alliance_fleet_off_the_schedule(self):
        self.assertEqual(
            self._listed(self._fleet(audience=self.unshown)), set()
        )

    def test_campaign_fleet_on_the_schedule(self):
        self.assertEqual(
            self._listed(self._fleet(campaign=self.campaign)),
            {ALLIANCE, ALLY_CORP, COORDINATION, ALLY},
        )

    def test_campaign_fleet_off_the_schedule(self):
        fleet = self._fleet(campaign=self.campaign, audience=self.unshown)
        self.assertEqual(self._listed(fleet), {COORDINATION, ALLY})

    def test_allied_fleet_with_an_audience(self):
        self.campaign.ally_fleet_audience = self.shown
        self.campaign.save()
        fleet = self._fleet(
            campaign=self.campaign, ally_fleet=True, audience=None
        )
        self.assertEqual(
            self._listed(fleet), {ALLIANCE, ALLY_CORP, COORDINATION, ALLY}
        )

    def test_allied_fleet_with_an_audience_off_the_schedule(self):
        self.campaign.ally_fleet_audience = self.unshown
        self.campaign.save()
        fleet = self._fleet(
            campaign=self.campaign, ally_fleet=True, audience=None
        )
        self.assertEqual(self._listed(fleet), {COORDINATION, ALLY})

    def test_allied_fleet_for_campaign_channels_only(self):
        fleet = self._fleet(
            campaign=self.campaign, ally_fleet=True, audience=None
        )
        self.assertEqual(
            self._listed(fleet), {ALLIANCE, ALLY_CORP, COORDINATION, ALLY}
        )

    def test_open_group_fleet_on_the_schedule(self):
        # The associate corporation follows the group.
        self.assertEqual(
            self._listed(self._group_fleet()),
            {ALLIANCE, ALLY_CORP, ASSOCIATE},
        )

    def test_group_fleet_of_a_group_not_followed(self):
        TribeGroupCorporationFollow.objects.all().delete()
        self.assertEqual(
            self._listed(self._group_fleet()), {ALLIANCE, ALLY_CORP}
        )

    def test_group_fleet_off_the_schedule(self):
        self.assertEqual(
            self._listed(self._group_fleet(on_schedule=False)), set()
        )

    def test_members_only_group_fleet(self):
        fleet = self._group_fleet(open_to_alliance=False, on_schedule=False)
        self.assertEqual(self._listed(fleet), set())

    def test_members_only_group_fleet_on_a_campaign_stays_from_allies(self):
        fleet = self._group_fleet(
            open_to_alliance=False,
            on_schedule=False,
            campaign=self.campaign,
        )
        self.assertEqual(self._listed(fleet), {COORDINATION})

    def test_private_standing_gang_cancelled_and_complete(self):
        for fields in (
            {"invite_only": True},
            {"type": "standing"},
            {"type": "gang"},
            {"status": "cancelled"},
            {"status": "complete"},
        ):
            with self.subTest(**fields):
                fleet = self._fleet(campaign=self.campaign, **fields)
                self.assertEqual(self._listed(fleet), set())

    def test_forming_now_stays_and_a_missed_start_drops(self):
        past = timezone.now() - timedelta(minutes=5)
        active = self._fleet(start_time=past, status="active")
        missed = self._fleet(start_time=past)
        self.assertEqual(self._listed(active), {ALLIANCE, ALLY_CORP})
        self.assertEqual(self._listed(missed), set())

    def test_fleet_in_a_draft_campaign(self):
        self.campaign.status = CampaignStatus.DRAFT
        self.campaign.save()
        self.assertEqual(
            self._listed(self._fleet(campaign=self.campaign)),
            {ALLIANCE, ALLY_CORP, COORDINATION},
        )

    def test_fleet_in_a_completed_campaign(self):
        self.campaign.status = CampaignStatus.COMPLETED
        self.campaign.save()
        self.assertEqual(
            self._listed(self._fleet(campaign=self.campaign)),
            {ALLIANCE, ALLY_CORP},
        )

    def test_undisclosed_campaign(self):
        self.campaign.undisclosed = True
        self.campaign.save()
        fleet = self._fleet(campaign=self.campaign)
        # The linker manages the campaign, so their server may see it.
        self.assertEqual(
            self._listed(fleet), {ALLIANCE, ALLY_CORP, COORDINATION, ALLY}
        )
        self.link.linked_by = None
        self.link.save()
        self.assertEqual(
            self._listed(fleet), {ALLIANCE, ALLY_CORP, COORDINATION}
        )

    # --- Clearance changes (D) -------------------------------------------

    def test_a_corporation_that_leaves_loses_alliance_fleets(self):
        fleet = self._fleet()
        self.corporation.alliance = self.associates
        self.corporation.save()
        self.assertEqual(self._listed(fleet), {ALLIANCE})
        self.corporation.alliance = self.fleet_alliance
        self.corporation.save()
        self.assertEqual(self._listed(fleet), {ALLIANCE, ALLY_CORP})

    def test_removing_the_fleets_scope_stops_allies(self):
        fleet = self._fleet(campaign=self.campaign)
        self.campaign.coordinator_scopes = ["timers"]
        self.campaign.save()
        self.assertNotIn(ALLY, self._listed(fleet))

    def test_a_linker_who_lost_access_stops_the_link(self):
        fleet = self._fleet(campaign=self.campaign)
        self.link.linked_by = self.outsider
        self.link.save()
        self.assertNotIn(ALLY, self._listed(fleet))

    def test_a_link_with_no_linker_keeps_matching(self):
        self.link.linked_by = None
        self.link.save()
        self.assertIn(
            ALLY, self._listed(self._fleet(campaign=self.campaign))
        )

    def test_a_paused_registration_lists_nothing(self):
        fleet = self._fleet()
        self.corporation_sub.paused_at = timezone.now()
        self.corporation_sub.save()
        self.assertEqual(self._listed(fleet), {ALLIANCE})

    # --- Filters only narrow (C) -----------------------------------------

    def test_campaign_and_tribe_group_filters(self):
        plain = self._fleet()
        in_campaign = self._fleet(campaign=self.campaign)
        group = self._group_fleet()
        self.alliance_sub.campaign = self.campaign
        self.alliance_sub.save()
        self.corporation_sub.tribe_group = self.group
        self.corporation_sub.save()
        self.assertNotIn(ALLIANCE, self._listed(plain))
        self.assertIn(ALLIANCE, self._listed(in_campaign))
        self.assertNotIn(ALLY_CORP, self._listed(plain))
        self.assertIn(ALLY_CORP, self._listed(group))

    def test_own_fleets_only(self):
        fleet = self._fleet()
        self.corporation_sub.own_fleets_only = True
        self.corporation_sub.save()
        self.assertNotIn(ALLY_CORP, self._listed(fleet))
        main = EveCharacter.objects.create(
            character_id=5,
            character_name="Boss",
            user=self.manager,
            corporation_id=self.corporation.corporation_id,
        )
        EvePlayer.objects.create(user=self.manager, primary_character=main)
        self.assertIn(ALLY_CORP, self._listed(fleet))

    # --- Union and precedence ---------------------------------------------

    def test_a_fleet_matched_twice_is_listed_once_at_the_higher_owner(self):
        self._register(
            ALLIANCE, "campaign_coordination", campaign=self.campaign
        )
        fleet = self._fleet(campaign=self.campaign)
        items = items_for(ALLIANCE, "schedule")
        self.assertEqual([item.key for item in items], [fleet.id])
        self.assertEqual(items[0].subscription.owner, "alliance")

    def test_an_ally_never_gets_another_campaigns_fleet(self):
        other = make_campaign(slug="other", short_code="OTH")
        self.assertNotIn(ALLY, self._listed(self._fleet(campaign=other)))
