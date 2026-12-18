"""Providers of the items a registration can receive.

A provider has ``candidates(purpose, registrations)``, the items that could
be posted now, and ``matches(registration, item, purpose)``, the owner's
clearance and the registration's filters together, checked at call time.
"""

from __future__ import annotations

PURPOSE_KINDS = {
    "schedule": "fleets",
    "fleet_pings": "fleets",
    "timerboard": "timers",
    "intel": "timers",
}

_providers: dict[str, object] = {}


def register_provider(kind: str, provider) -> None:
    _providers[kind] = provider


def provider_for(purpose: str):
    return _providers[PURPOSE_KINDS[purpose]]
