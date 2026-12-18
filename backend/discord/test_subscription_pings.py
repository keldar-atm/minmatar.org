"""Start pings and intel: table B of #3556."""

from unittest.mock import MagicMock, patch

from app.testing import auth_headers
from campaigns.services import discord_posts
from discord.models import DiscordFleetPing
from discord.subscriptions.pings import claim_ping
from discord.test_subscription_router import (
    ALLIANCE,
    ALLY,
    ALLY_CORP,
    ASSOCIATE,
    COORDINATION,
    PUBLIC,
    SubscriptionSetup,
)

GROUP_CHANNEL = 700


class PingTestCase(SubscriptionSetup):
    def setUp(self):
        super().setUp()
        self.shown.discord_channel_id = ALLIANCE
        self.shown.save()
        for channel, owner, target in (
            (ALLIANCE, "alliance", {}),
            (ALLY_CORP, "corporation", {"corporation": self.corporation}),
            (ASSOCIATE, "corporation", {"corporation": self.associate}),
            (PUBLIC, "corporation", {"corporation": self.public}),
            (
                COORDINATION,
                "campaign_coordination",
                {"campaign": self.campaign},
            ),
            (
                ALLY,
                "campaign_ally",
                {"campaign": self.campaign, "campaign_link": self.link},
            ),
        ):
            self._register(channel, owner, purpose="fleet_pings", **target)
        self.queue = MagicMock()
        for target in (
            "discord.outbox.queue_channel_message",
            "fleets.models.queue_channel_message",
        ):
            patcher = patch(target, self.queue)
            patcher.start()
            self.addCleanup(patcher.stop)
        patcher = patch("discord.subscriptions.boards.queue_boards")
        patcher.start()
        self.addCleanup(patcher.stop)

    def _posts(self):
        """channel -> payload, failing on a channel posted to twice."""
        posts = {}
        for call in self.queue.call_args_list:
            self.assertNotIn(call.args[0], posts)
            posts[call.args[0]] = call.kwargs["payload"]
        return posts

    def _start(self, fleet):
        """What FleetSchedule start does: notify, then activate."""
        fleet.notify_discord()
        fleet.status = "active"
        fleet.save()
        return self._posts()

    def test_alliance_fleet_pings_alliance_and_alliance_corps(self):
        posts = self._start(self._fleet())
        self.assertEqual(set(posts), {ALLIANCE, ALLY_CORP})
        self.assertEqual(posts[ALLIANCE]["content"], "@everyone")
        self.assertEqual(posts[ALLY_CORP]["content"], "@here")

    def test_one_ping_per_channel_with_every_registration_matching(self):
        posts = self._start(self._fleet(campaign=self.campaign))
        self.assertEqual(
            set(posts), {ALLIANCE, ALLY_CORP, COORDINATION, ALLY}
        )
        self.assertEqual(posts[COORDINATION]["content"], "@everyone")
        self.assertIn(self.campaign.name.upper(), str(posts[ALLY]))
        self.assertIn(f"/campaigns/{self.campaign.slug}/", str(posts[ALLY]))

    def test_restart_and_resave_ping_nothing(self):
        fleet = self._fleet(campaign=self.campaign)
        self._start(fleet)
        self.queue.reset_mock()
        fleet.save()
        fleet.status = "pending"
        fleet.save()
        self.assertEqual(self._start(fleet), {})

    def test_gang_and_standing_fleets_still_ping(self):
        for kind in ("gang", "standing"):
            self.queue.reset_mock()
            posts = self._start(self._fleet(type=kind, campaign=self.campaign))
            self.assertIn(ALLIANCE, posts, kind)
            self.assertIn(COORDINATION, posts, kind)

    def test_private_and_cancelled_never_ping_channels(self):
        with patch("fleets.tasks.post_private_fleet_start_ping.apply_async"):
            self.assertEqual(
                self._start(
                    self._fleet(invite_only=True, campaign=self.campaign)
                ),
                {},
            )
        fleet = self._fleet(status="cancelled", campaign=self.campaign)
        fleet.notify_discord()
        self.assertEqual(self._posts(), {})

    def test_activating_without_notify_pings_campaign_channels_only(self):
        fleet = self._fleet(campaign=self.campaign)
        fleet.status = "active"
        fleet.save()
        self.assertEqual(set(self._posts()), {COORDINATION, ALLY})

    def test_followed_group_fleet_reaches_the_follower(self):
        self.group.discord_channel_id = GROUP_CHANNEL
        self.group.save()
        fleet = self._group_fleet()
        with patch(
            "tribes.tasks.post_forwarded_fleet_message.apply_async"
        ) as forwarded, self.captureOnCommitCallbacks(execute=True):
            posts = self._start(fleet)
        self.assertEqual(set(posts), {GROUP_CHANNEL, ASSOCIATE})
        self.assertEqual(posts[ASSOCIATE]["content"], "@here")
        # The follow channel and the registration are different channels.
        forwarded.assert_called_once()

    def test_corporation_copy_has_no_custom_emoji(self):
        fleet = self._fleet(description="Bring <:strat:7> ships")
        posts = self._start(fleet)
        self.assertNotIn("<:strat:7>", str(posts[ALLY_CORP]["content"]))
        self.assertEqual(
            posts[ALLY_CORP]["allowed_mentions"], {"parse": ["everyone"]}
        )

    def test_claim_is_once_per_fleet_and_channel(self):
        self.assertTrue(claim_ping(1, 2))
        self.assertFalse(claim_ping(1, 2))
        self.assertTrue(claim_ping(1, 3))
        self.assertEqual(DiscordFleetPing.objects.count(), 2)

    def _preview(self):
        response = self.client.post(
            "/api/fleets/ping-preview",
            {"type": "strategic", "audience_id": self.shown.pk},
            content_type="application/json",
            **auth_headers(self.manager),
        )
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def test_preview_lists_registered_channels_or_warns(self):
        preview = self._preview()
        self.assertEqual(preview["also_posted_to"], ["1001"])
        self.assertTrue(preview["has_channel"])
        self.shown.discord_channel_id = None
        self.shown.save()
        preview = self._preview()
        self.assertEqual(preview["also_posted_to"], [])
        self.assertFalse(preview["has_channel"])

    def test_intel_follows_coordinator_scopes(self):
        for channel, owner, target in (
            (
                COORDINATION,
                "campaign_coordination",
                {"campaign": self.campaign},
            ),
            (
                ALLY,
                "campaign_ally",
                {"campaign": self.campaign, "campaign_link": self.link},
            ),
        ):
            self._register(channel, owner, purpose="intel", **target)
        self.assertEqual(
            discord_posts.intel_channels(self.campaign, "timers"),
            [COORDINATION, ALLY],
        )
        self.assertEqual(
            discord_posts.intel_channels(self.campaign, "structures"),
            [COORDINATION],
        )
