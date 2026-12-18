"""Which fleets a registration may receive."""

from __future__ import annotations

from django.db.models import Q
from django.utils import timezone

from campaigns.subscription_provider import (
    ally_receives,
    coordination_receives,
)
from discord.models import DiscordChannelSubscription as Subscription
from discord.subscriptions.registry import register_provider
from eveonline.helpers.characters import user_primary_character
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


def _corporation_gets(registration, fleet) -> bool:
    """An alliance corporation gets what the alliance gets, an associate one
    only the tribe groups it follows, any other nothing."""
    corporation = registration.corporation
    if corporation is None:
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


class FleetProvider:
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
