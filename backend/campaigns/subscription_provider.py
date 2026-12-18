"""What a campaign's registrations may receive, and its timers."""

from __future__ import annotations

from campaigns.models import CampaignStatus
from campaigns.services import disclosure, discord_posts
from discord.models import DiscordChannelSubscription as Subscription
from discord.subscriptions.registry import register_provider

# A server a coordinator linked hears nothing while the campaign is a draft.
ALLY_STATUSES = (
    CampaignStatus.SCHEDULED,
    CampaignStatus.ACTIVE,
    CampaignStatus.PAUSED,
)


def link_active(link) -> bool:
    """A link stops when whoever linked it may no longer link servers. One
    with no recorded linker keeps going."""
    # pylint: disable-next=import-outside-toplevel
    from campaigns.endpoints.discord_link_helpers import links_own_server

    user = link.linked_by
    if user is None:
        return True
    return disclosure.is_manager(user, link.campaign) or links_own_server(
        user, link.campaign
    )


def coordination_receives(registration) -> bool:
    return registration.campaign.status in discord_posts.POSTING_STATUSES


def ally_receives(registration, scope: str) -> bool:
    campaign = registration.campaign
    link = registration.campaign_link
    if campaign.status not in ALLY_STATUSES or link is None:
        return False
    if not disclosure.coordinator_may(campaign, scope) or not link_active(link):
        return False
    if campaign.undisclosed:
        return link.linked_by is not None and disclosure.sees_details(
            link.linked_by, campaign
        )
    return True


class TimerProvider:
    """Upcoming timers, for a campaign's own and linked servers only."""

    def entitled(self, registration, purpose) -> bool:
        del purpose
        if registration.campaign is None:
            return False
        if registration.owner == Subscription.Owner.COORDINATION:
            return coordination_receives(registration)
        if registration.owner == Subscription.Owner.ALLY:
            return ally_receives(registration, "timers")
        return False

    def frozen(self, registration) -> bool:
        return (
            registration.campaign is not None
            and registration.campaign.status
            not in discord_posts.POSTING_STATUSES
        )

    def render(self, items, registrations, home: bool) -> dict:
        """The campaign timerboard; several campaigns on one channel follow
        each other in one message."""
        del items, home
        campaigns = {row.campaign.pk: row.campaign for row in registrations}
        boards = [
            discord_posts.timerboard(campaigns[pk]) for pk in sorted(campaigns)
        ]
        if len(boards) == 1:
            return boards[0]
        bodies, foot = [], ""
        for board in boards:
            body, _, stamp = board["content"].rpartition("\n-# Updated")
            bodies.append(body + "\n")
            foot = f"-# Updated{stamp}"
        return {
            **boards[0],
            "content": discord_posts.clip(bodies, "", foot),
        }

    def candidates(self, purpose, registrations):
        del purpose
        found = {}
        for campaign in {row.campaign for row in registrations if row.campaign}:
            for timer, _ in discord_posts.upcoming_timers(campaign):
                found[timer.pk] = timer
        return sorted(found.values(), key=lambda timer: timer.timer)

    def matches(self, registration, timer, purpose) -> bool:
        return self.entitled(registration, purpose) and any(
            timer.pk == other.pk
            for other, _ in discord_posts.upcoming_timers(
                registration.campaign
            )
        )


register_provider("timers", TimerProvider())
