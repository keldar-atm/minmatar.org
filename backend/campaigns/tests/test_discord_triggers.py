"""Changes reach the boards: triggers and the old task names."""

from unittest.mock import patch

from django.test import TestCase, override_settings

from campaigns import tasks as campaign_tasks
from campaigns.models import CampaignStatus
from campaigns.tests.helpers import make_campaign
from discord.models import DiscordChannelSubscription as Subscription
from fleets.tasks import update_fleet_schedule


@override_settings(DISCORD_GUILD_ID=1)
class BoardTriggerTestCase(TestCase):
    def setUp(self):
        self.campaign = make_campaign(coordination_schedule_channel_id=13)
        Subscription.objects.all().delete()
        patcher = patch("discord.subscriptions.boards.queue_boards")
        self.queue = patcher.start()
        self.addCleanup(patcher.stop)

    def _queued(self):
        return {
            str(purpose)
            for call in self.queue.call_args_list
            for purpose in call.args[0]
        }

    def test_the_fleet_schedule_task_queues_the_schedule_boards(self):
        update_fleet_schedule()
        self.assertEqual(self._queued(), {"schedule"})

    def test_the_campaign_board_task_mirrors_then_queues(self):
        campaign_tasks.refresh_campaign_board(self.campaign.id, "timers")
        self.assertEqual(self._queued(), {"timerboard"})
        self.assertTrue(
            Subscription.objects.filter(campaign=self.campaign).exists()
        )

    def test_the_beat_task_mirrors_and_queues_every_board(self):
        campaign_tasks.refresh_campaign_boards()
        self.assertEqual(self._queued(), {"schedule", "timerboard"})
        self.assertTrue(
            Subscription.objects.filter(campaign=self.campaign).exists()
        )

    def test_a_campaign_status_change_refreshes_its_boards(self):
        with patch(
            "campaigns.services.discord_posts.queue_board_refresh"
        ) as refresh:
            self.campaign.status = CampaignStatus.PAUSED
            self.campaign.save()
        self.assertEqual(
            {call.args[1] for call in refresh.call_args_list},
            {"timers", "schedule"},
        )
