"""The schedule and fleet ping channels on a corporation's own Discord
(docs/discord/subscriptions.md)."""

from __future__ import annotations

from discord.models import (
    DiscordChannelSubscription as Subscription,
)
from discord.subscriptions import boards, permissions
from discord.subscriptions.channels import channel_row
from eveonline.helpers.corporations.discord_bot import is_connected
from eveonline.helpers.corporations.fleet_follows import (
    ELIGIBLE_TYPES,
    FollowError,
    GuildView,
    bot_ready,
)
from eveonline.models import EveCorporation

PURPOSES = (Subscription.Purpose.SCHEDULE, Subscription.Purpose.FLEET_PINGS)


def _rows(corporation):
    return Subscription.objects.filter(
        corporation=corporation, owner=Subscription.Owner.CORPORATION
    ).select_related("channel", "registered_by")


def _linker(user) -> str:
    # pylint: disable-next=import-outside-toplevel
    from eveonline.helpers.characters import user_primary_character

    if user is None:
        return ""
    main = user_primary_character(user)
    return main.character_name if main else user.username


def subscriptions_response(corporation: EveCorporation) -> dict:
    """The Settings tab's schedule and pings pickers."""
    ready = bot_ready(corporation)
    view = (
        GuildView(corporation.discord_guild.guild_id)
        if ready and corporation.type in ELIGIBLE_TYPES
        else None
    )
    channels = view.channels.values() if view else []
    return {
        "bot_ready": ready,
        "eligible": corporation.type in ELIGIBLE_TYPES,
        "channels": [
            {"id": str(c["id"]), "name": c.get("name", "")}
            for c in sorted(
                channels, key=lambda c: (c.get("position", 0), int(c["id"]))
            )
        ],
        "subscriptions": [
            {
                "purpose": row.purpose,
                "channel_id": str(row.channel.channel_id),
                "channel_name": row.channel.name,
                "own_fleets_only": row.own_fleets_only,
                "pause_on_exposure": row.pause_on_exposure,
                "registered_by": _linker(row.registered_by),
                "last_posted_at": row.last_posted_at,
                "last_error": row.last_error,
                "paused": row.paused_at is not None,
                "paused_reason": row.paused_reason,
                "exposed": sorted(
                    row.exposures.filter(resolved_at__isnull=True).values_list(
                        "name", flat=True
                    )
                ),
            }
            for row in _rows(corporation).order_by("purpose")
        ],
    }


def save_subscription(corporation, purpose: str, payload, user) -> None:
    """Pick, change or (with no channel) remove one purpose's channel."""
    if purpose not in PURPOSES:
        raise FollowError("unknown_purpose")
    current = _rows(corporation).filter(purpose=purpose).first()
    if not payload.channel_id:
        _rows(corporation).filter(purpose=purpose).delete()
        boards.queue_boards((purpose,))
        return
    if corporation.type not in ELIGIBLE_TYPES:
        raise FollowError("not_eligible")
    if not is_connected(corporation) or not bot_ready(corporation):
        raise FollowError("not_connected")
    if not payload.channel_id.isdigit():
        raise FollowError("unknown_channel")
    guild_id = corporation.discord_guild.guild_id
    channel_id = int(payload.channel_id)
    moved = current is None or current.channel.channel_id != channel_id
    name = ""
    if moved:
        problem = permissions.post_problem(guild_id, channel_id)
        if problem:
            raise FollowError(problem)
        view = GuildView(guild_id)
        name = view.channels.get(channel_id, {}).get("name", "")
    channel = channel_row(guild_id, channel_id, name)
    if current is None:
        current = Subscription(
            purpose=purpose,
            owner=Subscription.Owner.CORPORATION,
            corporation=corporation,
        )
    if moved:
        current.registered_by = user
        current.last_error = ""
        current.last_posted_at = None
    current.channel = channel
    current.own_fleets_only = payload.own_fleets_only
    current.pause_on_exposure = payload.pause_on_exposure
    if not payload.pause_on_exposure:
        current.paused_at, current.paused_reason = None, ""
    current.save()
    boards.queue_boards((purpose,))
