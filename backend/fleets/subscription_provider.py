"""Which fleets a registration may receive."""

from __future__ import annotations

from django.db.models import Q
from django.utils import timezone

from app.links import new_player_fleet_guide_url, upcoming_fleets_url
from campaigns.services import discord_posts
from campaigns.subscription_provider import (
    ally_receives,
    coordination_receives,
)
from discord.models import DiscordChannelSubscription as Subscription
from discord.subscriptions.registry import register_provider
from eveonline.helpers.characters import user_primary_character
from fleets.helpers import schedule_message as lines_of
from fleets.models import CAMPAIGN_FLEET_TYPES, EveFleet
from fleets.signals import fleet_on_schedule_message
from tribes.models import TribeGroupCorporationFollow


def _follows(corporation, group_id) -> bool:
    return any(
        follow.is_forwarding()
        for follow in TribeGroupCorporationFollow.objects.filter(
            corporation=corporation,
            tribe_group_id=group_id,
            status=TribeGroupCorporationFollow.STATUS_APPROVED,
        ).select_related("corporation__alliance", "corporation__faction")
    )


def _runs(fleet, corporation) -> bool:
    main = user_primary_character(fleet.created_by)
    return bool(main and main.corporation_id == corporation.corporation_id)


def _on_own_server(registration) -> bool:
    """A corporation that moved or unlinked its server gets nothing on the
    old one."""
    corporation = registration.corporation
    return bool(corporation) and (
        corporation.discord_guild_id == registration.channel.guild_id
    )


def _corporation_gets(registration, fleet) -> bool:
    """An alliance corporation gets what the alliance gets, an associate one
    only the tribe groups it follows, any other nothing."""
    corporation = registration.corporation
    if not _on_own_server(registration):
        return False
    if registration.own_fleets_only and not _runs(fleet, corporation):
        return False
    if corporation.type == "alliance":
        return True
    if corporation.type == "associate":
        return bool(fleet.host_group_id) and _follows(
            corporation, fleet.host_group_id
        )
    return False


SHARED_OWNERS = (
    Subscription.Owner.ALLIANCE,
    Subscription.Owner.CORPORATION,
)


def _one_campaign(registrations):
    """The campaign every registration belongs or narrows to, else None."""
    campaigns = {row.campaign for row in registrations}
    return campaigns.pop() if len(campaigns) == 1 else None


def _buttons(registrations) -> list[dict]:
    campaign = _one_campaign(registrations)
    campaign_only = campaign is not None and all(
        row.owner not in SHARED_OWNERS for row in registrations
    )
    board = (
        discord_posts.campaign_url(campaign, "fleets")
        if campaign_only
        else upcoming_fleets_url()
    )
    return [
        {
            "type": 1,
            "components": [
                {"type": 2, "style": 5, "label": label, "url": url}
                for label, url in (
                    ("View Fleet Board", board),
                    ("New Player Instructions", new_player_fleet_guide_url()),
                )
            ],
        }
    ]


class FleetProvider:
    def entitled(self, registration, purpose) -> bool:
        """Whether this registration may receive fleets at all right now."""
        del purpose
        owner = registration.owner
        if owner == Subscription.Owner.ALLIANCE:
            return True
        if owner == Subscription.Owner.CORPORATION:
            corporation = registration.corporation
            return _on_own_server(registration) and corporation.type in (
                "alliance",
                "associate",
            )
        if owner == Subscription.Owner.COORDINATION:
            return coordination_receives(registration)
        return ally_receives(registration, "fleets")

    def _pings(self, registration, fleet) -> bool:
        """Whether this fleet's start ping belongs on the registration."""
        if not self.entitled(registration, Subscription.Purpose.FLEET_PINGS):
            return False
        owner = registration.owner
        if owner not in SHARED_OWNERS:
            if fleet.campaign_id != registration.campaign_id:
                return False
            return not (
                owner == Subscription.Owner.ALLY
                and fleet.host_group_id
                and not fleet.open_to_alliance
            )
        if (
            registration.campaign_id
            and fleet.campaign_id != registration.campaign_id
        ) or (
            registration.tribe_group_id
            and fleet.host_group_id != registration.tribe_group_id
        ):
            return False
        corporation = registration.corporation
        if (
            owner == Subscription.Owner.CORPORATION
            and registration.own_fleets_only
            and not _runs(fleet, corporation)
        ):
            return False
        if fleet.host_group_id:
            # Only a follower hears a group fleet outside the group.
            return (
                owner == Subscription.Owner.CORPORATION
                and fleet.open_to_alliance
                and _follows(corporation, fleet.host_group_id)
            )
        if (
            owner == Subscription.Owner.CORPORATION
            and corporation.type != "alliance"
        ):
            return False
        audience = fleet.effective_audience
        return bool(audience and audience.discord_channel_id)

    def frozen(self, registration) -> bool:
        """A finished campaign keeps its own boards as they were."""
        return (
            registration.owner not in SHARED_OWNERS
            and registration.campaign.status
            not in discord_posts.POSTING_STATUSES
        )

    def render(self, items, registrations, home: bool) -> dict:
        """One schedule: fleets by formup, then open tribe group fleets.
        ``home`` is the alliance server, the only one with our emoji."""
        by_location: dict[str, list[str]] = {}
        tribe_fleets = []
        for item in items:
            fleet, shared = item.obj, item.subscription.owner in SHARED_OWNERS
            if shared and fleet.host_group_id:
                tribe_fleets.append(fleet)
                continue
            location = fleet.formup_location
            name = location.location_name if location else "No Location"
            write = lines_of.alliance_line if shared else lines_of.campaign_line
            by_location.setdefault(name, []).append(write(fleet, home))

        head = "## Fleet Schedule"
        campaign = _one_campaign(registrations)
        if campaign is not None:
            head += f" · {campaign.name}"
        head += "\n"

        body = []
        for name in sorted(
            by_location, key=lambda name: (name == "No Location", name)
        ):
            body.append(f"\n**{name}**\n")
            body.extend(by_location[name])
        if not body:
            body = [discord_posts.NO_FLEETS_LINE]
        reserve = lines_of.tribe_section_reserve(tribe_fleets)
        content = discord_posts.clip(body, head, reserve=reserve)
        content += lines_of.tribe_fleets_section(content, tribe_fleets, home)
        return {
            "content": content,
            "allowed_mentions": discord_posts.NO_MENTIONS,
            "components": _buttons(registrations),
        }

    def candidates(self, purpose, registrations):
        """Fleets still to form up, and the ones forming now. Private,
        standing and gang fleets are never scheduled."""
        del purpose, registrations
        return (
            EveFleet.objects.filter(
                Q(start_time__gte=timezone.now()) | Q(status="active")
            )
            .exclude(status__in=("cancelled", "complete"))
            .exclude(type__in=CAMPAIGN_FLEET_TYPES)
            .exclude(invite_only=True)
            .select_related(
                "location",
                "audience",
                "doctrine",
                "created_by",
                "host_group__tribe",
                "campaign__ally_fleet_audience",
            )
            .order_by("start_time", "pk")
        )

    def matches(self, registration, fleet, purpose) -> bool:
        if purpose == Subscription.Purpose.FLEET_PINGS:
            return self._pings(registration, fleet)
        del purpose
        owner = registration.owner
        narrowed = owner in (
            Subscription.Owner.ALLIANCE,
            Subscription.Owner.CORPORATION,
        )
        if (
            narrowed
            and registration.campaign_id
            and fleet.campaign_id != registration.campaign_id
        ):
            return False
        if (
            registration.tribe_group_id
            and fleet.host_group_id != registration.tribe_group_id
        ):
            return False
        if narrowed:
            if not fleet_on_schedule_message(fleet):
                return False
            return (
                owner == Subscription.Owner.ALLIANCE
                or _corporation_gets(registration, fleet)
            )
        if fleet.campaign_id != registration.campaign_id:
            return False
        if owner == Subscription.Owner.COORDINATION:
            return coordination_receives(registration)
        # Never a members-only group fleet on someone else's server.
        if fleet.host_group_id and not fleet.open_to_alliance:
            return False
        return ally_receives(registration, "fleets")


register_provider("fleets", FleetProvider())
