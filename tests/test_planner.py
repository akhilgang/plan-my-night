"""Full pipeline on recorded fixtures: four finders -> solver -> narrator (no network, no LLM)."""

import datetime as dt

import yaml

from core.planner import plan_night
from core.schemas import NightRequest, TimeWindow
from core.tool_results import ToolError
from tests.finders_fake import FakeMCP, dineout_responses, food_responses, instamart_responses, scenes_responses

SETTINGS = yaml.safe_load(open("config/settings.yaml"))
BASKET = yaml.safe_load(open("config/morning_basket.yaml"))
CTX = {"address_id": "ADDR-SECRET"}
REQ = NightRequest(date=dt.date(2026, 12, 20), area="Indiranagar", area_lat=12.9719, area_lng=77.6412, party_size=2,
                   budget_inr=20000, time_window=TimeWindow(start=dt.time(10), end=dt.time(23, 59)),
                   vibe=["brunch"], dessert_prefs=["brownie"])


from core.demo import all_responses  # noqa: E402


def _open_tables():
    """Every restaurant the finder opens has the recorded slots (the fixture only has slots for one)."""
    from core.demo import fx
    slots, details = fx("dineout_slots"), fx("dineout_details")
    return all_responses({
        ("dineout", "get_available_slots"): lambda a: {**slots, "restaurantId": a.get("restaurantId")},
        ("dineout", "get_restaurant_details"): lambda a: {**details, "restaurantId": a.get("restaurantId")},
    })


async def test_plan_night_end_to_end_fixtures():
    res = await plan_night(REQ, FakeMCP(all_responses()), CTX, SETTINGS, BASKET, groq=None)
    assert res.no_plan is None and res.plans
    p = res.plans[0]
    assert p.event.id == "100116232" and p.dessert is not None and p.basket.meets_min_order
    assert all(c.sources for c in p.costs) and p.why
    assert p.total <= REQ.budget_inr


async def test_food_server_error_still_plans():
    res = await plan_night(REQ, FakeMCP(all_responses({("food", "search_menu"): ToolError("Service down")})),
                           CTX, SETTINGS, BASKET)
    assert res.plans and all(p.dessert is None for p in res.plans)
    assert any(n.startswith("food:") for n in res.notes)
    assert "no dessert found" in res.plans[0].flags


async def test_scenes_error_still_plans_without_event():
    r = _open_tables()
    r[("scenes", "discover_events")] = TimeoutError("slow")
    res = await plan_night(REQ, FakeMCP(r), CTX, SETTINGS, BASKET)
    assert res.plans and all(p.event is None for p in res.plans)
    assert "no event found" in res.plans[0].flags
    assert any(n.startswith("scenes:") for n in res.notes)


async def test_no_event_wanted_skips_scenes():
    mcp = FakeMCP(_open_tables())
    res = await plan_night(REQ.model_copy(update={"want_event": False}), mcp, CTX, SETTINGS, BASKET)
    assert res.plans and all(p.event is None for p in res.plans)
    assert "scenes" not in {s for s, _, _ in mcp.calls}


async def test_event_over_budget_searches_dinner_near_the_area():
    mcp = FakeMCP(_open_tables())
    res = await plan_night(REQ.model_copy(update={"budget_inr": 2200}), mcp, CTX, SETTINGS, BASKET)
    searches = [(a["latitude"], a["longitude"]) for s, n, a in mcp.calls if n == "search_restaurants_dineout"]
    assert (REQ.area_lat, REQ.area_lng) in searches
    assert res.plans and res.plans[0].event is None


async def test_skips_dinner_and_dessert_when_not_wanted():
    mcp = FakeMCP(all_responses())
    res = await plan_night(REQ.model_copy(update={"want_dinner": False, "want_dessert": False}), mcp, CTX, SETTINGS, BASKET)
    assert res.plans and {s for s, _, _ in mcp.calls} == {"scenes", "instamart"}


async def test_dineout_searches_around_event_venues():
    mcp = FakeMCP(all_responses())
    res = await plan_night(REQ, mcp, CTX, SETTINGS, BASKET)
    venue = res.plans[0].event
    searches = [a for s, n, a in mcp.calls if n == "search_restaurants_dineout"]
    assert searches and all((a["latitude"], a["longitude"]) == (venue.lat, venue.lng) for a in searches)
    opened = [a for s, n, a in mcp.calls if n == "get_available_slots"]
    assert len(opened) <= 3


async def test_dinner_search_uses_venue_locality_without_prefs():
    mcp = FakeMCP(all_responses())
    res = await plan_night(REQ, mcp, CTX, SETTINGS, BASKET)
    venue_area = res.plans[0].event.area
    assert venue_area
    assert [a["query"] for s, n, a in mcp.calls if n == "search_restaurants_dineout"] == [venue_area]


async def test_throttled_caps_concurrent_swiggy_calls():
    import asyncio

    from core.planner import Throttled

    class Slow:
        live = peak = 0

        async def call(self, server, name, args=None, **kw):
            Slow.live += 1
            Slow.peak = max(Slow.peak, Slow.live)
            await asyncio.sleep(0.01)
            Slow.live -= 1
            return {}
    t = Throttled(Slow(), max_concurrent=3)
    await asyncio.gather(*(t.call("food", "x", {}) for _ in range(12)))
    assert Slow.peak == 3


async def test_plan_night_uses_throttle():
    import asyncio

    class Peaky(FakeMCP):
        live = peak = 0

        async def call(self, *a, **kw):
            Peaky.live += 1
            Peaky.peak = max(Peaky.peak, Peaky.live)
            await asyncio.sleep(0.005)
            try:
                return await super().call(*a, **kw)
            finally:
                Peaky.live -= 1
    res = await plan_night(REQ, Peaky(all_responses()), CTX,
                           {**SETTINGS, "swiggy": {**SETTINGS["swiggy"], "max_concurrent_calls": 2}}, BASKET)
    assert res.plans and Peaky.peak == 2


def test_friendly_error_for_rate_limit_and_cancel():
    import asyncio

    import httpx

    from core.planner import friendly_error
    r = httpx.Response(429, request=httpx.Request("POST", "https://mcp.swiggy.com/food"))
    assert "rate-limiting" in friendly_error(httpx.HTTPStatusError("x", request=r.request, response=r))
    assert "rate-limiting" in friendly_error(BaseExceptionGroup("g", [httpx.HTTPStatusError("x", request=r.request, response=r)]))
    assert "couldn't connect" in friendly_error(asyncio.CancelledError())
    assert "log in" in friendly_error(Exception("401 Unauthorized")).lower()


async def test_run_plan_opens_session_and_resolves_context(monkeypatch):
    from core import planner

    class FakeSession(FakeMCP):
        async def __aenter__(self):
            return self

        async def __aexit__(self, *e):
            return None
    sess = FakeSession({**all_responses(), ("food", "get_addresses"): {"addresses": [{"id": "A1"}]}})
    monkeypatch.setattr(planner, "SwiggyMCP", lambda: sess)
    res = await planner.run_plan(REQ, SETTINGS, BASKET, groq=None)
    assert res.plans
    assert any(a.get("addressId") == "A1" for s, n, a in sess.calls if s == "instamart")


async def test_groq_request_budget_per_plan():
    from tests.test_finders import FakeLLM
    llm = FakeLLM({"ranked": ["100116232"], "why": ["Brunch, then home."]})
    await plan_night(REQ.model_copy(update={"vibe": ["something different"]}), FakeMCP(all_responses()), CTX,
                     SETTINGS, BASKET, groq=llm)
    assert len(llm.calls) == 2          # vibe ranking + why-lines (sentence parsing is the third, outside)
    llm2 = FakeLLM({"why": ["x"]})
    await plan_night(REQ, FakeMCP(all_responses()), CTX, SETTINGS, BASKET, groq=llm2)
    assert len(llm2.calls) == 1         # keyword hit: no vibe ranking


async def test_event_without_coords_also_searches_dinner_near_the_area(monkeypatch):
    import asyncio
    from core import planner
    from core.schemas import SpecialistResult
    from tests.test_solver import event, table
    searched = []

    async def fake_finder(server, req, mcp, ctx, cfg, **kw):
        searched.append((req.area, req.area_lat))
        return SpecialistResult(server="dineout", options=[table(f"r{len(searched)}")])
    monkeypatch.setattr(planner, "run_finder", fake_finder)

    async def scenes():
        return SpecialistResult(server="scenes", options=[event("a"), event("b", lat=None, lng=None)])
    res = await planner._dinner_near_venues(REQ, asyncio.ensure_future(scenes()), None, CTX, {}, [])
    assert (REQ.area, REQ.area_lat) in searched and len(searched) == 2
    origins = {o.restaurant_id: o.search_origin for o in res.options}
    assert origins["r1"] is not None and None in origins.values()
