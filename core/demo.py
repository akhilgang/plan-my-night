"""Offline sample night: the real planner over recorded, scrubbed Swiggy responses (tests/fixtures).

Used by the page's "Try a sample night" button and by the tests. No network, no login, no LLM needed.
"""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from typing import Any, Callable

from core.schemas import NightRequest, PlanResult, TimeWindow

FX = Path(__file__).resolve().parent.parent / "tests" / "fixtures"
SAMPLE_SENTENCE = "Sunday out in Indiranagar for 2, ₹6,000, a brunch party, brownies delivered after"


def fx(name: str) -> Any:
    return json.loads((FX / f"{name}.json").read_text())


class FixtureMCP:
    """Stands in for SwiggyMCP: responses keyed by (server, tool) -> callable(args) or data."""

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


def food_responses() -> dict:
    return {("food", "search_menu"): fx("food_search_menu")}


def instamart_responses(out_of_stock: bool = False) -> dict:
    files = {k: fx(f"im_search_{k}") for k in ("yogurt", "banana", "apple", "dark_chocolate")}
    goto = fx("im_goto_synthetic")
    if out_of_stock:
        for d in [goto, *files.values()]:
            for p in (d.get("products") or []) + (d.get("similarProducts") or []):
                for v in p.get("variations") or []:
                    v["isInStockAndAvailable"] = False

    def search(a):
        q = a.get("query", "").lower()
        for key, word in (("yogurt", "yogurt"), ("yogurt", "curd"), ("banana", "banana"), ("apple", "apple"),
                          ("dark_chocolate", "chocolate")):
            if word in q:
                return files[key]
        return {"products": []}
    return {("instamart", "your_go_to_items"): goto, ("instamart", "search_products"): search}


def all_responses(override: dict | None = None) -> dict:
    r = {**scenes_responses(), **dineout_responses(), **food_responses(), **instamart_responses()}
    r.update(override or {})
    return r


def sample_request() -> NightRequest:
    """The recorded data is for Sunday 20 Dec 2026 around Indiranagar (a 12:30 brunch, dinner slots that evening)."""
    return NightRequest(raw_prompt=SAMPLE_SENTENCE, date=dt.date(2026, 12, 20), area="Indiranagar", area_lat=12.9719,
                        area_lng=77.6412, party_size=2, budget_inr=6000,
                        time_window=TimeWindow(start=dt.time(10), end=dt.time(23, 59)),
                        vibe=["brunch"], dessert_prefs=["brownie"])


async def run_sample(settings: dict, basket_cfg: dict, groq=None) -> tuple[NightRequest, PlanResult]:
    from core.planner import plan_night
    req = sample_request()
    return req, await plan_night(req, FixtureMCP(all_responses()), {"address_id": "SAMPLE"}, settings, basket_cfg,
                                 groq=groq)
