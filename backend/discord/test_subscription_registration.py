"""Registering channels: table F of #3556."""

from unittest.mock import patch

from django.contrib.auth.models import User
from django.db.models import signals
from django.test import Client, override_settings

from app.test import TestCase
from app.testing import make_token
from campaigns.models import CampaignDiscordLink
from campaigns.tests.helpers import make_campaign
from discord.admin import AllianceSubscriptionForm
from discord.models import (
    DiscordChannel,
    DiscordChannelSubscription as Subscription,
    DiscordGuild,
)
from discord.subscriptions.permissions import (
    channel_permissions,
    post_problem,
)
from eveonline.constants import MINMATAR_FLEET_ASSOCIATES_ALLIANCE_ID
from eveonline.models import EveAlliance, EveCharacter, EveCorporation

GUILD = 4100
BOT = 555
VIEW, SEND, ADMIN = 1 << 10, 1 << 11, 1 << 3
CLIENT = "discord.subscriptions.permissions.DiscordClient"
CHANNELS = [
    {"id": "880", "name": "schedule", "type": 0},
    {"id": "881", "name": "hidden", "type": 0, "hidden": True},
]


def fake_discord(client):
    api = client.return_value
    api.get_guild_channels_raw.return_value = [
        dict(
            channel,
            permission_overwrites=(
                [{"id": str(GUILD), "type": 0, "allow": "0", "deny": str(VIEW)}]
                if channel.get("hidden")
                else []
            ),
        )
        for channel in CHANNELS
    ]
    api.get_roles.return_value = [
        {"id": str(GUILD), "permissions": str(VIEW | SEND)}
    ]
    api.get_current_user.return_value = {"id": str(BOT)}
    api.get_guild_member_raw.return_value = {"roles": []}
    api.get_guild.return_value = {"owner_id": "1"}
    return api


class PermissionOrderTestCase(TestCase):
    def _perms(self, roles=(), overwrites=(), everyone=VIEW, **kwargs):
        all_roles = [{"id": GUILD, "permissions": everyone}] + [
            {"id": role_id, "permissions": bits} for role_id, bits in roles
        ]
        return channel_permissions(
            guild_id=GUILD,
            user_id=BOT,
            roles=all_roles,
            member_role_ids=[role_id for role_id, _ in roles],
            overwrites=list(overwrites),
            **kwargs,
        )

    @staticmethod
    def _over(target, allow=0, deny=0, kind=0):
        return {"id": target, "type": kind, "allow": allow, "deny": deny}

    def test_the_server_owner_sees_everything(self):
        perms = self._perms(
            everyone=0, overwrites=[self._over(GUILD, deny=VIEW)], owner_id=BOT
        )
        self.assertTrue(perms & VIEW)

    def test_administrator_ignores_overwrites(self):
        perms = self._perms(
            roles=[(9, ADMIN)], overwrites=[self._over(GUILD, deny=VIEW)]
        )
        self.assertTrue(perms & VIEW)

    def test_an_everyone_overwrite_hides_the_channel(self):
        perms = self._perms(overwrites=[self._over(GUILD, deny=VIEW)])
        self.assertFalse(perms & VIEW)

    def test_a_role_allow_beats_another_roles_deny(self):
        perms = self._perms(
            roles=[(9, 0), (10, 0)],
            overwrites=[self._over(9, deny=VIEW), self._over(10, allow=VIEW)],
        )
        self.assertTrue(perms & VIEW)

    def test_a_member_overwrite_wins(self):
        perms = self._perms(
            roles=[(9, 0)],
            overwrites=[
                self._over(9, allow=VIEW),
                self._over(BOT, deny=VIEW, kind=1),
            ],
        )
        self.assertFalse(perms & VIEW)

    @patch(CLIENT)
    def test_a_channel_the_bot_cannot_use_is_named(self, client):
        fake_discord(client)
        self.assertIsNone(post_problem(GUILD, 880))
        self.assertIn("can't see or post", post_problem(GUILD, 881))
        self.assertIn("not in the server", post_problem(GUILD, 999))
        client.return_value.get_roles.side_effect = RuntimeError("down")
        self.assertIn("did not answer", post_problem(GUILD, 880))


@override_settings(DISCORD_GUILD_ID=1)
class CorporationRegistrationTestCase(TestCase):
    def setUp(self):
        super().setUp()
        for uid in (
            "populate_eve_character_public_data",
            "populate_eve_character_private_data",
        ):
            signals.post_save.disconnect(sender=EveCharacter, dispatch_uid=uid)
        ceo = EveCharacter.objects.create(
            character_id=2001, character_name="Ceo", user=self.user
        )
        alliance = EveAlliance.objects.create(
            alliance_id=MINMATAR_FLEET_ASSOCIATES_ALLIANCE_ID,
            name="Associates",
        )
        self.corporation = EveCorporation.objects.create(
            corporation_id=98838663,
            name="M-EXC",
            ceo=ceo,
            alliance=alliance,
            discord_guild=DiscordGuild.objects.create(
                guild_id=GUILD, name="M-EXC"
            ),
            discord_bot_status=EveCorporation.DISCORD_BOT_OK,
        )
        patcher = patch(CLIENT)
        fake_discord(patcher.start())
        self.addCleanup(patcher.stop)

    def _call(self, method, path="", user=None, data=None):
        kwargs = {
            "HTTP_AUTHORIZATION": f"Bearer {make_token(user or self.user)}"
        }
        if data is not None:
            kwargs["data"] = data
            kwargs["content_type"] = "application/json"
        url = (
            "/api/eveonline/corporations/corporations/98838663/"
            f"discord/subscriptions{path}"
        )
        return getattr(Client(), method)(url, **kwargs)

    def _put(self, purpose="schedule", channel="880", user=None, **extra):
        return self._call(
            "put", f"/{purpose}", user, {"channel_id": channel, **extra}
        )

    def test_a_director_registers_and_a_repeat_updates(self):
        response = self._put()
        self.assertEqual(response.status_code, 200, response.content)
        response = self._put(own_fleets_only=True, pause_on_exposure=True)
        row = Subscription.objects.get(owner="corporation")
        self.assertEqual(row.channel.channel_id, 880)
        self.assertEqual(row.channel.name, "schedule")
        self.assertTrue(row.own_fleets_only and row.pause_on_exposure)
        self.assertEqual(row.registered_by, self.user)
        listed = response.json()["subscriptions"]
        self.assertEqual(
            [(s["purpose"], s["channel_name"]) for s in listed],
            [("schedule", "schedule")],
        )
        self.assertIn(
            {"id": "880", "name": "schedule"}, response.json()["channels"]
        )

    def test_no_channel_removes_the_registration(self):
        self._put()
        response = self._put(channel=None)
        self.assertEqual(response.status_code, 200, response.content)
        self.assertFalse(
            Subscription.objects.filter(owner="corporation").exists()
        )

    def test_others_are_refused(self):
        member = User.objects.create(username="member")
        self.assertEqual(self._put(user=member).status_code, 403)
        self.assertEqual(self._call("get", user=member).status_code, 403)

    def test_refusals_save_nothing(self):
        self.assertEqual(self._put(channel="881").status_code, 400)
        self.assertEqual(self._put(channel="999").status_code, 400)
        self.assertEqual(self._put(purpose="intel").status_code, 400)
        self.corporation.alliance = None
        self.corporation.save()
        self.assertEqual(self._put().status_code, 400)
        self.assertFalse(Subscription.objects.filter(owner="corporation"))


@override_settings(DISCORD_GUILD_ID=1)
class AllianceAdminTestCase(TestCase):
    def test_only_alliance_server_channels(self):
        home = DiscordGuild.objects.create(guild_id=1, name="Alliance")
        away = DiscordGuild.objects.create(guild_id=2, name="Away")
        for guild, ok in ((home, True), (away, False)):
            channel = DiscordChannel.objects.create(
                guild=guild,
                channel_id=guild.guild_id * 10,
                name="c",
                channel_type="text",
            )
            form = AllianceSubscriptionForm(
                data={"channel": channel.pk, "purpose": "schedule"}
            )
            self.assertEqual(form.is_valid(), ok, form.errors)
        self.assertEqual(form.errors["channel"][0][:4], "Only")


class LinkTakeoverTestCase(TestCase):
    def setUp(self):
        super().setUp()
        self.campaign = make_campaign()
        self.gone = User.objects.create(username="gone")
        self.invited = User.objects.create(username="invited")
        self.link = CampaignDiscordLink.objects.create(
            campaign=self.campaign, guild_id=GUILD, linked_by=self.gone
        )
        for target, value in (
            (
                "campaigns.endpoints.discord_link_helpers.links_own_server",
                lambda user, campaign: user == self.invited,
            ),
            (
                "campaigns.services.coordination.text_channels",
                lambda guild_id: [{"id": "880", "name": "schedule"}],
            ),
            (
                "discord.subscriptions.permissions.post_problem",
                lambda guild_id, channel_id: None,
            ),
        ):
            patcher = patch(target, side_effect=value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def _patch(self):
        return Client().patch(
            f"/api/campaigns/{self.campaign.slug}/discord-links/{self.link.id}",
            data={"schedule_channel_id": "880"},
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {make_token(self.invited)}",
        )

    def test_a_link_whose_linker_lost_access_can_be_taken_over(self):
        response = self._patch()
        self.assertEqual(response.status_code, 200, response.content)
        self.link.refresh_from_db()
        self.assertEqual(self.link.linked_by, self.invited)
        row = Subscription.objects.get(campaign_link=self.link)
        self.assertEqual(row.registered_by, self.invited)

    def test_an_active_link_stays_with_its_linker(self):
        with patch(
            "campaigns.subscription_provider.link_active", return_value=True
        ):
            self.assertEqual(self._patch().status_code, 403)
