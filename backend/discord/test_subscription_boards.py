"""The one message a channel keeps: what it says."""

from datetime import timedelta

from django.test import override_settings
from django.utils import timezone

from campaigns.models import CampaignStatus
from discord.models import DiscordChannel, DiscordGuild
from discord.subscriptions.render import render
from discord.test_subscription_router import (
    ALLIANCE,
    ALLY,
    ALLY_CORP,
    COORDINATION,
    SubscriptionSetup,
)
from eveonline.models import EveLocation
from structures.models import EveStructureTimer

EMOJI = {"strategic": {"name": "strat", "id": "7"}}


@override_settings(DISCORD_GUILD_ID=1, DISCORD_FLEET_EMOJIS=EMOJI)
class ScheduleMessageTestCase(SubscriptionSetup):
    def _content(self, channel=ALLIANCE, purpose="schedule"):
        return render(channel, purpose)["content"]

    def _location(self, location_id, name):
        return EveLocation.objects.create(
            location_id=location_id,
            location_name=name,
            short_name=name,
            solar_system_id=1,
            solar_system_name=name,
        )

    def _button(self, channel):
        return render(channel, "schedule")["components"][0]["components"][0]

    def test_locations_alphabetical_no_location_last_then_tribe_fleets(self):
        soon = timezone.now() + timedelta(hours=1)
        self._fleet(start_time=soon)
        self._fleet(location=self._location(2, "Zed"))
        self._fleet(location=self._location(3, "Amamake"))
        self._group_fleet(objective="Belt run")
        content = self._content()
        order = [
            content.index(text)
            for text in (
                "## Fleet Schedule\n",
                "**Amamake**",
                "**Zed**",
                "**No Location**",
                "### Tribe fleets",
                "Belt run",
                "-# Open to the alliance",
            )
        ]
        self.assertEqual(order, sorted(order))

    def test_forming_now(self):
        self._fleet(
            start_time=timezone.now() - timedelta(minutes=1), status="active"
        )
        self.assertIn("**forming now**", self._content())

    def test_empty(self):
        self.assertIn(
            "- No upcoming fleets, go touch grass you nerd", self._content()
        )

    def test_long_message_is_clipped(self):
        for _ in range(40):
            self._fleet()
            self._group_fleet(objective="x" * 60)
        content = self._content()
        self.assertLessEqual(len(content), 2000)
        self.assertIn("more", content)
        self.assertIn("### Tribe fleets", content)

    def test_custom_emoji_only_on_the_alliance_server(self):
        self._fleet(campaign=self.campaign)
        self._group_fleet()
        self.assertNotIn("<:strat:7>", self._content(ALLY))
        self.assertNotIn("<:strat:7>", self._content(ALLY_CORP))
        home, _ = DiscordGuild.objects.get_or_create(
            guild_id=1, defaults={"name": "Alliance"}
        )
        DiscordChannel.objects.filter(channel_id=ALLIANCE).update(guild=home)
        self.assertIn("<:strat:7>", self._content(ALLIANCE))

    def test_header_and_board_button(self):
        self.assertTrue(self._content().startswith("## Fleet Schedule\n"))
        self.assertIn("/fleets", self._button(ALLIANCE)["url"])
        self.assertNotIn("/campaigns/", self._button(ALLIANCE)["url"])
        for channel in (ALLY, COORDINATION):
            self.assertTrue(
                self._content(channel).startswith(
                    "## Fleet Schedule · Test Push\n"
                )
            )
            self.assertIn(
                "/campaigns/test-push/#fleets", self._button(channel)["url"]
            )

    def test_shared_channel_header_has_no_campaign_name(self):
        self._register(
            ALLIANCE, "campaign_coordination", campaign=self.campaign
        )
        self.assertTrue(self._content().startswith("## Fleet Schedule\n"))

    def test_no_mentions(self):
        self._fleet(campaign=self.campaign, objective="@everyone")
        self.assertEqual(
            render(ALLY, "schedule")["allowed_mentions"], {"parse": []}
        )

    def test_nothing_to_render_without_an_entitled_registration(self):
        self.assertIsNone(render(12345, "schedule"))
        self.campaign.coordinator_scopes = []
        self.campaign.save()
        self.assertIsNone(render(ALLY, "schedule"))

    def test_timerboard_follows_the_timers_scope(self):
        self._register(
            ALLY,
            "campaign_ally",
            purpose="timerboard",
            campaign=self.campaign,
            campaign_link=self.link,
        )
        EveStructureTimer.objects.create(
            name="Loose timer",
            type="astrahus",
            state="armor",
            timer=timezone.now() + timedelta(hours=6),
            system_name="Kamela",
            campaign=self.campaign,
        )
        self.assertIn("Loose timer", self._content(ALLY, "timerboard"))
        self.campaign.coordinator_scopes = ["fleets"]
        self.campaign.save()
        self.assertIsNone(render(ALLY, "timerboard"))
        self.campaign.status = CampaignStatus.DRAFT
        self.campaign.coordinator_scopes = ["timers"]
        self.campaign.save()
        self.assertIsNone(render(ALLY, "timerboard"))
