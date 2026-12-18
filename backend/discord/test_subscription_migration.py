"""The one-time copy of channel settings into registrations (0033)."""

from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase, override_settings, tag
from django.utils import timezone

BEFORE = [("discord", "0032_channel_subscriptions")]
AFTER = [("discord", "0033_copy_channel_settings")]


@tag("migration")
class CopyChannelSettingsMigrationTestCase(TransactionTestCase):
    def _executor(self):
        executor = MigrationExecutor(connection)
        executor.loader.build_graph()
        return executor

    def tearDown(self):
        executor = self._executor()
        executor.migrate(executor.loader.graph.leaf_nodes())
        super().tearDown()

    def _migrate(self, seed):
        executor = self._executor()
        executor.migrate(BEFORE)
        apps = executor.loader.project_state(BEFORE).apps
        # Building the test database already ran the copy once.
        apps.get_model("discord", "DiscordChannelSubscription").objects.all(
        ).delete()
        apps.get_model("discord", "DiscordBoard").objects.all().delete()
        seed(apps)
        executor = self._executor()
        executor.migrate(AFTER)
        return executor.loader.project_state(AFTER).apps

    def _campaign(self, apps, slug="war", **channels):
        return apps.get_model("campaigns", "Campaign").objects.create(
            slug=slug,
            short_code=slug.upper(),
            name=slug,
            start_at=timezone.now(),
            end_at=timezone.now(),
            **channels,
        )

    def _rows(self, apps):
        model = apps.get_model("discord", "DiscordChannelSubscription")
        return sorted(
            model.objects.values_list(
                "channel__channel_id", "purpose", "owner"
            )
        )

    @override_settings(
        DISCORD_GUILD_ID=1, DISCORD_FLEET_SCHEDULE_CHANNEL_ID=50
    )
    def test_every_column_and_the_setting_become_registrations(self):
        def seed(apps):
            campaign = self._campaign(
                apps,
                coordination_schedule_channel_id=13,
                coordination_fleets_channel_id=11,
            )
            apps.get_model("campaigns", "CampaignDiscordLink").objects.create(
                campaign=campaign, guild_id=2, intel_channel_id=22
            )

        apps = self._migrate(seed)
        self.assertEqual(
            self._rows(apps),
            [
                (11, "fleet_pings", "campaign_coordination"),
                (13, "schedule", "campaign_coordination"),
                (22, "intel", "campaign_ally"),
                (50, "schedule", "alliance"),
            ],
        )
        keys = apps.get_model(
            "discord", "DiscordChannelSubscription"
        ).objects.values_list("key", flat=True)
        self.assertEqual(len(set(keys)), 4)
        self.assertNotIn("", keys)

    @override_settings(DISCORD_GUILD_ID=1, DISCORD_FLEET_SCHEDULE_CHANNEL_ID=0)
    def test_an_unset_schedule_setting_creates_nothing(self):
        apps = self._migrate(lambda apps: None)
        self.assertEqual(self._rows(apps), [])

    @override_settings(DISCORD_GUILD_ID=1, DISCORD_FLEET_SCHEDULE_CHANNEL_ID=0)
    def test_boards_keep_their_message_and_shared_channels_merge(self):
        def seed(apps):
            board = apps.get_model("campaigns", "CampaignDiscordBoard")
            first = self._campaign(apps, "one")
            second = self._campaign(apps, "two")
            board.objects.create(
                campaign=first,
                channel_id=7,
                kind="timers",
                message_id=700,
            )
            board.objects.create(
                campaign=first,
                channel_id=8,
                kind="schedule",
                message_id=800,
            )
            board.objects.create(
                campaign=second,
                channel_id=8,
                kind="schedule",
                message_id=801,
            )

        apps = self._migrate(seed)
        boards = apps.get_model("discord", "DiscordBoard").objects.order_by(
            "channel_id"
        )
        self.assertEqual(
            list(
                boards.values_list(
                    "channel_id", "purpose", "message_id", "extra_message_ids"
                )
            ),
            [(7, "timerboard", 700, []), (8, "schedule", 801, [800])],
        )
