"""The lines of a fleet schedule message."""

from __future__ import annotations

import logging

from django.conf import settings

from app.links import site_url
from tribes.helpers.publishing import group_page_path

logger = logging.getLogger(__name__)

DISCORD_MESSAGE_LIMIT = 2000
TRIBE_FLEETS_HEADING = "### Tribe fleets\n"
TRIBE_FLEETS_FOOTER = (
    "-# Open to the alliance: message the FC or apply on the group's page."
)


def get_fleet_emoji(fleet_type):
    """Get the emoji string in format <:name:id> for a fleet type"""
    logger.info("Getting fleet emoji for %s", fleet_type)
    if fleet_type in settings.DISCORD_FLEET_EMOJIS:
        emoji = settings.DISCORD_FLEET_EMOJIS[fleet_type]
        name, emoji_id = emoji["name"], emoji["id"]
        return f"<:{name}:{emoji_id}>"
    return ""


def _fc_name(fleet) -> str:
    commander = fleet.fleet_commander
    return commander.character_name if commander else ""


def _when(fleet) -> str:
    return (
        f"{fleet.start_time.strftime('%Y-%m-%d %H:%M')} EVE "
        f"(<t:{int(fleet.start_time.timestamp())}>)"
    )


def _forming(fleet) -> str:
    return " · **forming now**" if fleet.status == "active" else ""


def alliance_line(fleet, emoji: bool) -> str:
    mark = get_fleet_emoji(fleet.type) if emoji else ""
    mark = f"{mark} " if mark else ""
    return f"- {mark}{_when(fleet)} {_fc_name(fleet)}{_forming(fleet)}\n"


def campaign_line(fleet, emoji: bool) -> str:
    mark = get_fleet_emoji(fleet.type) if emoji else ""
    mark = f"{mark} " if mark else ""
    name = _fc_name(fleet)
    line = f"- {mark}{_when(fleet)}" + (f" {name}" if name else "")
    if fleet.objective:
        line += f" · {fleet.objective}"
    return line + _forming(fleet) + "\n"


def tribe_fleet_line(fleet, emoji: bool = True) -> str:
    group = fleet.host_group
    mark = get_fleet_emoji(fleet.type) if emoji else ""
    group_url = site_url(group_page_path(group))
    line = (
        f"- {mark} {_when(fleet)} {_fc_name(fleet)} · "
        f"[{group.name}](<{group_url}>) ({group.tribe.name})"
    )
    title = fleet.objective or (fleet.doctrine.name if fleet.doctrine else "")
    if title:
        line += f" · {title}"
    return line + _forming(fleet) + "\n"


def tribe_fleets_section(
    message: str, tribe_fleets: list, emoji: bool = True
) -> str:
    """The "### Tribe fleets" part of the schedule message.

    Empty when no open group fleet asked to be on the schedule, so the
    message is unchanged. Lines that would take the message past Discord's
    2000 characters become one "…and N more" line.
    """
    if not tribe_fleets:
        return ""
    head = ("" if message.endswith("\n") else "\n") + "\n"
    head += TRIBE_FLEETS_HEADING
    budget = DISCORD_MESSAGE_LIMIT - len(message) - len(head)
    budget -= len(TRIBE_FLEETS_FOOTER)
    lines = [tribe_fleet_line(fleet, emoji) for fleet in tribe_fleets]
    shown = []
    for index, line in enumerate(lines):
        left = len(lines) - index - 1
        more = f"…and {left} more\n" if left else ""
        if len("".join(shown)) + len(line) + len(more) > budget:
            break
        shown.append(line)
    hidden = len(lines) - len(shown)
    body = "".join(shown)
    if hidden:
        body += f"…and {hidden} more\n"
    return head + body + TRIBE_FLEETS_FOOTER


def tribe_section_reserve(tribe_fleets: list) -> int:
    """Room the main list leaves so the tribe section still fits."""
    if not tribe_fleets:
        return 0
    return (
        len("\n\n" + TRIBE_FLEETS_HEADING)
        + len(f"…and {len(tribe_fleets)} more\n")
        + len(TRIBE_FLEETS_FOOTER)
    )
