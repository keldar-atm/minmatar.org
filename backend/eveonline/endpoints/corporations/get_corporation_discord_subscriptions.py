"""GET /corporations/{corporation_id}/discord/subscriptions - the schedule
and fleet ping channels on the corporation's Discord."""

from app.errors import ErrorResponse
from authentication import AuthBearer
from eveonline.endpoints.corporations.schemas import CorporationSubscriptions
from eveonline.helpers.corporations.discord_subscriptions import (
    subscriptions_response,
)
from eveonline.helpers.corporations.permissions import (
    can_edit_corporation_settings,
)
from eveonline.helpers.corporations.profile import load_corporation

PATH = "corporations/{corporation_id}/discord/subscriptions"
METHOD = "get"
ROUTE_SPEC = {
    "response": {
        200: CorporationSubscriptions,
        403: ErrorResponse,
        404: ErrorResponse,
    },
    "auth": AuthBearer(),
    "summary": (
        "Fleet schedule and ping channels on this corporation's Discord "
        "(CEO and directors)"
    ),
}


def get_corporation_discord_subscriptions(request, corporation_id: int):
    corporation = load_corporation(corporation_id)
    if corporation is None:
        return 404, ErrorResponse(detail="Corporation not found")
    if not can_edit_corporation_settings(request.user, corporation):
        return 403, ErrorResponse(detail="Not authorised")
    return subscriptions_response(corporation)
