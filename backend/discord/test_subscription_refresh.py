"""Keeping each channel's one message current."""

from datetime import timedelta
from unittest.mock import MagicMock, patch

from django.test import override_settings
from django.utils import timezone
from requests import HTTPError

from campaigns.models import CampaignStatus
from discord.models import (
    DiscordBoard,
    DiscordChannelSubscription as Subscription,
)
from discord.subscriptions import boards
from discord.test_subscription_router import (
    ALLIANCE,
    ALLY,
    SubscriptionSetup,
)

BOT = "42"


def _http_error(status):
    return HTTPError(response=MagicMock(status_code=status))


@override_settings(DISCORD_GUILD_ID=1)
class RefreshBoardTestCase(SubscriptionSetup):
    def setUp(self):
        super().setUp()
        self.discord = MagicMock()
        self.discord.get_bot_user.return_value = {"id": BOT}
        self.discord.get_messages.return_value = []
        self.discord.create_message.return_value.json.return_value = {
            "id": "900"
        }

    def _refresh(self, channel=ALLIANCE, purpose="schedule"):
        boards.refresh_board(channel, purpose, client=self.discord)

    def _board(self, channel=ALLIANCE):
        return DiscordBoard.objects.filter(channel_id=channel).first()

    def test_posts_once_then_edits_only_on_change(self):
        self._refresh()
        self.assertEqual(self._board().message_id, 900)
        self.discord.reset_mock()
        self._refresh()
        self.discord.create_message.assert_not_called()
        self.discord.update_message.assert_not_called()
        self._fleet()
        self._refresh()
        self.discord.update_message.assert_called_once()
        self.discord.create_message.assert_not_called()
        self.assertIsNone(self._board().claimed_at)
        self.alliance_sub.refresh_from_db()
        self.assertIsNotNone(self.alliance_sub.last_posted_at)

    def test_a_deleted_message_is_posted_again_once(self):
        self._refresh()
        self._fleet()
        self.discord.update_message.side_effect = _http_error(404)
        self.discord.create_message.return_value.json.return_value = {
            "id": "901"
        }
        self._refresh()
        self.assertEqual(self._board().message_id, 901)

    def test_first_alliance_post_removes_only_the_bots_old_messages(self):
        self.discord.get_messages.return_value = [
            {"id": "1", "author": {"id": BOT}},
            {"id": "2", "author": {"id": "7"}},
        ]
        self._refresh()
        self.discord.delete_message.assert_called_once_with(ALLIANCE, 1)

    def test_other_channels_keep_the_bots_messages(self):
        self.discord.get_messages.return_value = [
            {"id": "1", "author": {"id": BOT}}
        ]
        self._refresh(ALLY)
        self.discord.delete_message.assert_not_called()

    def test_merged_boards_extra_messages_are_deleted(self):
        DiscordBoard.objects.create(
            channel_id=ALLY,
            purpose="schedule",
            message_id=5,
            extra_message_ids=[6],
        )
        self._refresh(ALLY)
        self.discord.delete_message.assert_called_once_with(ALLY, 6)
        self.assertEqual(self._board(ALLY).extra_message_ids, [])

    def test_a_claimed_board_is_left_to_its_sender(self):
        DiscordBoard.objects.create(
            channel_id=ALLIANCE,
            purpose="schedule",
            claimed_at=timezone.now(),
        )
        self._refresh()
        self.discord.create_message.assert_not_called()

    def test_a_stale_claim_is_taken_over(self):
        DiscordBoard.objects.create(
            channel_id=ALLIANCE,
            purpose="schedule",
            claimed_at=timezone.now() - timedelta(hours=1),
        )
        self._refresh()
        self.discord.create_message.assert_called_once()

    def test_a_change_made_while_sending_is_sent_too(self):
        def post(*args, **kwargs):
            self._fleet()
            response = MagicMock()
            response.json.return_value = {"id": "900"}
            return response

        self.discord.create_message.side_effect = post
        self._refresh()
        self.discord.update_message.assert_called_once()

    def test_a_refused_channel_records_the_error_and_releases(self):
        self.discord.create_message.side_effect = _http_error(403)
        self._refresh()
        self.alliance_sub.refresh_from_db()
        self.assertIn("403", self.alliance_sub.last_error)
        self.assertIsNone(self._board().claimed_at)
        self.discord.create_message.side_effect = None
        self._refresh()
        self.alliance_sub.refresh_from_db()
        self.assertEqual(self.alliance_sub.last_error, "")

    def test_removing_the_registration_deletes_message_and_board(self):
        self._refresh()
        Subscription.objects.filter(pk=self.alliance_sub.pk).delete()
        self._refresh()
        self.discord.delete_message.assert_called_with(ALLIANCE, 900)
        self.assertIsNone(self._board())

    def test_a_scope_removed_deletes_the_board(self):
        self._refresh(ALLY)
        self.campaign.coordinator_scopes = []
        self.campaign.save()
        self._refresh(ALLY)
        self.assertIsNone(self._board(ALLY))

    def test_a_finished_campaign_and_a_pause_leave_the_board(self):
        self._refresh(ALLY)
        self.campaign.status = CampaignStatus.COMPLETED
        self.campaign.save()
        self._refresh(ALLY)
        self.assertIsNotNone(self._board(ALLY))
        self._refresh()
        self.alliance_sub.paused_at = timezone.now()
        self.alliance_sub.save()
        self._refresh()
        self.assertIsNotNone(self._board())
        self.discord.delete_message.assert_not_called()

    def test_queue_boards_covers_registrations_and_leftover_boards(self):
        DiscordBoard.objects.create(channel_id=8, purpose="schedule")
        with patch(
            "discord.tasks.refresh_board.apply_async"
        ) as queued, self.captureOnCommitCallbacks(execute=True):
            boards.queue_boards(("schedule",))
        channels = {call.kwargs["args"][0] for call in queued.call_args_list}
        self.assertIn(8, channels)
        self.assertIn(ALLIANCE, channels)
