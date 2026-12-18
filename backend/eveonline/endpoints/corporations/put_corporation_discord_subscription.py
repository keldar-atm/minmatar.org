"""PUT /corporations/{corporation_id}/discord/subscriptions/{purpose} - pick
the channel for the fleet schedule or fleet pings, or none."""

from app.errors import ErrorResponse
from authentication import AuthBearer
from eveonline.endpoints.corporations.schemas import (
    CorporationSubscriptions,
    CorporationSubscriptionUpdate,
)
from eveonline.helpers.corporations.discord_subscriptions import (
    save_subscription,
    subscriptions_response,
)
from eveonline.helpers.corporations.fleet_follows import FollowError
from eveonline.helpers.corporations.permissions import (
    can_edit_corporation_settings,
)
from eveonline.helpers.corporations.profile import load_corporation

PATH = "corporations/{corporation_id}/discord/subscriptions/{purpose}"
METHOD = "put"
ROUTE_SPEC = {
    "response": {
        200: CorporationSubscriptions,
        400: ErrorResponse,
        403: ErrorResponse,
        404: ErrorResponse,
    },
    "auth": AuthBearer(),
    "summary": (
        "Pick the channel for the fleet schedule or fleet pings on this "
        "corporation's Discord (CEO and directors)"
    ),
    "description": (
        "purpose is schedule or fleet_pings; no channel_id removes it. "
        "Errors: not_eligible (not an Alliance or Associate corporation), "
        "not_connected, unknown_channel, unknown_purpose, or why the bot "
        "can't post in the channel."
    ),
}


def put_corporation_discord_subscription(
    request,
    corporation_id: int,
    purpose: str,
    payload: CorporationSubscriptionUpdate,
):
    corporation = load_corporation(corporation_id)
    if corporation is None:
        return 404, ErrorResponse(detail="Corporation not found")
    if not can_edit_corporation_settings(request.user, corporation):
        return 403, ErrorResponse(detail="Not authorised")
    try:
        save_subscription(corporation, purpose, payload, request.user)
    except FollowError as error:
        return error.status, ErrorResponse(detail=error.code)
    return subscriptions_response(corporation)
