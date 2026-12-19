"""Rule-based finders against recorded Swiggy fixtures (no network, no LLM)."""

import datetime as dt

from core.evidence import Evidence  # noqa: F401
from core.finders import run_finder
from core.finders.base import Caller, keyword_score
from core.finders.scenes import find_events
from core.schemas import NightRequest, TimeWindow
from core.tool_results import ToolError
from tests.finders_fake import FakeMCP, scenes_responses

CTX = {"address_id": "ADDR-SECRET"}


def req(**kw):
    base = dict(date=dt.date(2026, 12, 20), area="Indiranagar", area_lat=12.9719, area_lng=77.6412,
                party_size=2, budget_inr=2500, time_window=TimeWindow(start=dt.time(10), end=dt.time(23, 59)))
    return NightRequest(**{**base, **kw})


async def test_caller_injects_and_records():
    mcp = FakeMCP(scenes_responses())
    c = Caller(mcp, "scenes", req(), CTX)
    data = await c.call("discover_events", {})
    assert data["events"]
    assert mcp.calls == [("scenes", "discover_events", {"latitude": 12.9719, "longitude": 77.6412})]
    assert len(c.evidence.records) == 1 and c.calls == 1


async def test_caller_food_gets_address_not_coordinates():
    mcp = FakeMCP({("food", "search_menu"): {"items": []}})
    await Caller(mcp, "food", req(), CTX).call("search_menu", {"query": "brownie"})
    assert mcp.calls[0][2] == {"query": "brownie", "addressId": "ADDR-SECRET"}


async def test_caller_tool_error_returns_none():
    mcp = FakeMCP({("scenes", "discover_events"): ToolError("Invalid x")})
    c = Caller(mcp, "scenes", req(), CTX)
    assert await c.call("discover_events", {}) is None
    assert c.errors == ["discover_events: Invalid x"] and c.evidence.records == []


def test_keyword_score():
    assert keyword_score("Stand-Up Comedy Night", ["stand-up comedy"]) == 1.0
    assert keyword_score("Jazz Evening", ["comedy"]) == 0
    assert keyword_score("Comedy Jam", ["stand-up comedy"]) == 0.5
    assert keyword_score("anything", []) == 0


async def test_find_events_from_fixtures():
    mcp = FakeMCP(scenes_responses())
    r = req(vibe=["brunch"])
    c = Caller(mcp, "scenes", r, CTX)
    sel = await find_events(r, c, {})
    assert sel.picks and sel.picks[0].event_id == "100116232" and sel.picks[0].show_id == "100616488"
    assert sel.picks[0].ticket_id != "1492072"      # not the Kids Pass
    res = await run_finder("scenes", r, FakeMCP(scenes_responses()), CTX, {})
    assert res.rejected == [] and len(res.options) == 1
    assert res.options[0].ticket_name == "Unlimited Food & Mocktails Pass" and res.options[0].price_per_person == 999


async def test_find_events_wrong_date_finds_nothing():
    res = await run_finder("scenes", req(date=dt.date(2026, 12, 22)), FakeMCP(scenes_responses()), CTX, {})
    assert res.options == [] and res.rejected == []


async def test_find_events_party_larger_than_inventory_skips():
    r = req(party_size=10)
    shows = scenes_responses()
    listing = shows[("scenes", "list_event_shows")]({"eventId": "100116232"})
    for g in listing["eventShowListing"]["dateGroupedEventShow"]:
        for s in g["eventShow"]:
            for t in s["tickets"]:
                t["availableInventory"] = 3
    res = await run_finder("scenes", r, FakeMCP(shows), CTX, {})
    assert res.options == []


# ----------------------------------------------------------------------------- dineout

from core.finders.dineout import find_tables  # noqa: E402
from tests.finders_fake import dineout_responses  # noqa: E402


def dinner_req(**kw):
    return req(date=dt.date(2026, 12, 19), time_window=TimeWindow(start=dt.time(18), end=dt.time(23, 59)), **kw)


async def test_find_tables_from_fixtures():
    mcp = FakeMCP(dineout_responses())
    r = dinner_req(dinner_prefs=["andhra"])
    sel = await find_tables(r, Caller(mcp, "dineout", r, CTX), {"max_dinner_distance_km": 2.0})
    assert [p.restaurant_id for p in sel.picks] == ["1175144"]
    search = [a for s, n, a in mcp.calls if n == "search_restaurants_dineout"]
    assert search[0]["query"] == "andhra" and "sortKey" not in search[0] and None not in search[0].values()
    res = await run_finder("dineout", r, FakeMCP(dineout_responses()), CTX, {"max_dinner_distance_km": 2.0})
    assert res.rejected == [] and res.options and all(o.slots for o in res.options)
    assert all(s.time.date() == dt.date(2026, 12, 19) and s.time.hour >= 18 for s in res.options[0].slots)


async def test_find_tables_no_prefs_searches_area():
    mcp = FakeMCP(dineout_responses())
    r = dinner_req()
    await find_tables(r, Caller(mcp, "dineout", r, CTX), {"max_dinner_distance_km": 2.0})
    assert [a["query"] for s, n, a in mcp.calls if n == "search_restaurants_dineout"] == ["Indiranagar"]


async def test_find_tables_drops_far_restaurants():
    mcp = FakeMCP(dineout_responses())
    r = dinner_req()
    sel = await find_tables(r, Caller(mcp, "dineout", r, CTX), {"max_dinner_distance_km": 0.5})
    assert sel.picks == []    # 1175144 is 2 km away, beyond 0.5 + 1


# ----------------------------------------------------------------------------- food + instamart

import yaml  # noqa: E402

from core.finders.food import find_delivery  # noqa: E402
from core.finders.instamart import cocoa_pct, find_basket  # noqa: E402
from tests.finders_fake import food_responses, instamart_responses  # noqa: E402

BASKET_CFG = yaml.safe_load(open("config/morning_basket.yaml"))


async def test_find_delivery_from_fixtures():
    mcp = FakeMCP(food_responses())
    r = req(dessert_prefs=["brownie"])
    sel = await find_delivery(r, Caller(mcp, "food", r, CTX), {})
    assert 1 <= len(sel.picks) <= 3
    assert all(1 <= len(p.items) <= 2 for p in sel.picks)
    assert mcp.calls[0][2] == {"query": "brownie", "addressId": "ADDR-SECRET"}
    res = await run_finder("food", r, FakeMCP(food_responses()), CTX, {})
    assert res.rejected == [] and res.options
    for o in res.options:   # every item comes from the pick's own restaurant
        assert len({i.menu_item_id for i in o.items}) == len(o.items)


async def test_find_delivery_default_query_is_dessert():
    mcp = FakeMCP(food_responses())
    await find_delivery(req(), Caller(mcp, "food", req(), CTX), {})
    assert [a["query"] for s, n, a in mcp.calls] == ["dessert"]


def test_cocoa_pct():
    assert cocoa_pct("Amul Dark Chocolate 55%") == 55
    assert cocoa_pct("Lindt Excellence 70% Cocoa") == 70
    assert cocoa_pct("Cadbury Bournville Rich Cocoa 70% Dark Chocolate") == 70
    assert cocoa_pct("Amul Dark Chocolate") is None


async def test_find_basket_from_fixtures():
    r = req()
    mcp = FakeMCP(instamart_responses())
    sel = await find_basket(r, Caller(mcp, "instamart", r, CTX), BASKET_CFG)
    assert sel.yogurt.chosen_spin_id and sel.dark_chocolate.chosen_spin_id
    assert len(sel.fruits) == 2 and all(f.chosen_spin_id for f in sel.fruits)
    assert mcp.calls[0][1] == "your_go_to_items"
    res = await run_finder("instamart", r, FakeMCP(instamart_responses()), CTX, BASKET_CFG)
    b = res.options[0]
    assert res.rejected == [] and b.meets_min_order
    assert "Greek" in b.yogurt.chosen.name and "Blueberry" not in b.yogurt.chosen.name
    assert cocoa_pct(b.dark_chocolate.chosen.name) >= 70
    names = [f.chosen.name.lower() for f in b.fruits]
    assert "banana" in names[0] and "apple" in names[1]


async def test_find_basket_nothing_in_stock():
    r = req()
    res = await run_finder("instamart", r, FakeMCP(instamart_responses(out_of_stock=True)), CTX, BASKET_CFG)
    b = res.options[0]
    assert b.yogurt.chosen is None and b.yogurt.note == "No yogurt in stock at your address"
    assert b.dark_chocolate.chosen is None and not b.meets_min_order


async def test_event_option_carries_locality():
    res = await run_finder("scenes", req(vibe=["brunch"]), FakeMCP(scenes_responses()), CTX, {})
    assert res.options[0].area == "Whitefield"


# ----------------------------------------------------------------------------- optional Groq vibe ranking

from core.finders.scenes import rank_by_vibe  # noqa: E402
from core.llm import LLMUnavailable  # noqa: E402


class FakeLLM:
    def __init__(self, out=None, fail=False):
        self.out, self.fail, self.calls = out, fail, []

    async def complete_json(self, models, system, user, max_tokens=800):
        self.calls.append(user)
        if self.fail:
            raise LLMUnavailable("down")
        return self.out


ROWS = [{"eventId": "1", "eventName": "Jazz Night"}, {"eventId": "2", "eventName": "Pottery Workshop"},
        {"eventId": "3", "eventName": "Mini Golf"}]


async def test_rank_by_vibe_ignores_invented_ids():
    llm = FakeLLM({"ranked": ["2", "999", "3"]})
    scores = await rank_by_vibe(ROWS, ["something hands-on"], llm, ["m"])
    assert set(scores) == {"2", "3"} and scores["2"] > scores["3"]


async def test_rank_by_vibe_unavailable_gives_empty():
    assert await rank_by_vibe(ROWS, ["x"], FakeLLM(fail=True), ["m"]) == {}
    assert await rank_by_vibe(ROWS, ["x"], FakeLLM({"ranked": "nope"}), ["m"]) == {}


async def test_find_events_uses_llm_only_without_keyword_hits():
    llm = FakeLLM({"ranked": ["100110671"]})
    mcp = FakeMCP(scenes_responses())
    r = req(vibe=["something different"])
    await find_events(r, Caller(mcp, "scenes", r, CTX), {}, groq=llm, models=["m"])
    opened = [a["eventId"] for s, n, a in mcp.calls if n == "list_event_shows"]
    assert opened[0] == "100110671" and len(llm.calls) == 1
    llm2 = FakeLLM({"ranked": ["100110671"]})
    r2 = req(vibe=["brunch"])
    await find_events(r2, Caller(FakeMCP(scenes_responses()), "scenes", r2, CTX), {}, groq=llm2, models=["m"])
    assert llm2.calls == []


# ----------------------------------------------------------------------------- Scenes: search by interest

def _search_only_responses():
    """The fixture event is missing from the featured list and only reachable through search_events."""
    r = scenes_responses()
    r[("scenes", "discover_events")] = {"events": [], "collectionChips": []}
    r[("scenes", "search_events")] = lambda a: {"suggestions": [
        {"eventId": "999", "eventName": "Brunch Party Hyderabad", "location": "Madhapur, Hyderabad"},
        {"eventId": "100116232", "eventName": "Brunch Ka Scene", "location": "Jollygunj, Bangalore"},
    ]} if a.get("query") == "brunch" else {"suggestions": []}
    return r


async def test_scenes_searches_each_interest_and_keeps_bengaluru():
    mcp = FakeMCP(_search_only_responses())
    res = await run_finder("scenes", req(vibe=["brunch", "jazz", "comedy"]), mcp, CTX, {})
    assert [o.id for o in res.options] == ["100116232"]
    assert [a["query"] for s, n, a in mcp.calls if n == "search_events"] == ["brunch", "jazz"]   # at most 2
    opened = [a["eventId"] for s, n, a in mcp.calls if n == "list_event_shows"]
    assert "999" not in opened


async def test_searched_event_gets_locality_from_location():
    res = await run_finder("scenes", req(vibe=["brunch"]), FakeMCP(_search_only_responses()), CTX, {})
    assert res.options[0].area == "Jollygunj"


async def test_no_interests_means_no_search():
    mcp = FakeMCP(scenes_responses())
    await run_finder("scenes", req(), mcp, CTX, {})
    assert not [n for s, n, a in mcp.calls if n == "search_events"]
