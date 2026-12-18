"""Fixture-backed fake SwiggyMCP for finder tests: responses keyed by (server, tool) -> callable(args) or data."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable

FX = Path(__file__).parent / "fixtures"


def fx(name: str) -> Any:
    return json.loads((FX / f"{name}.json").read_text())


class FakeMCP:
    def __init__(self, responses: dict[tuple[str, str], Callable[[dict], Any] | Any]):
        self.responses = responses
        self.calls: list[tuple[str, str, dict]] = []

    async def call(self, server: str, name: str, args: dict | None = None, **kw) -> Any:
        args = dict(args or {})
        self.calls.append((server, name, args))
        r = self.responses.get((server, name), {})
        if isinstance(r, BaseException):
            raise r
        return r(args) if callable(r) else r


def scenes_responses() -> dict:
    shows = fx("scenes_shows")
    empty = {"eventShowListing": {"dateGroupedEventShow": []}}
    return {
        ("scenes", "discover_events"): fx("scenes_discover"),
        ("scenes", "list_event_shows"): lambda a: shows if a.get("eventId") == "100116232" else empty,
    }


def dineout_responses() -> dict:
    details, slots = fx("dineout_details"), fx("dineout_slots")
    return {
        ("dineout", "search_restaurants_dineout"): fx("dineout_search"),
        ("dineout", "get_restaurant_details"): lambda a: details if a.get("restaurantId") == "1175144" else {},
        ("dineout", "get_available_slots"):
            lambda a: slots if a.get("restaurantId") == "1175144" else {"restaurantId": a.get("restaurantId"), "slots": []},
    }
