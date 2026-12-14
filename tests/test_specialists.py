"""The specialist loop with a scripted fake Claude and a fixture-backed fake MCP (no network, no key)."""

import datetime as dt
import json
from pathlib import Path
from types import SimpleNamespace as NS

from core.agents import specialists as sp
from core.schemas import NightRequest, TimeWindow

FX = Path(__file__).parent / "fixtures"


def fx(n):
    return json.loads((FX / f"{n}.json").read_text())


class FakeMCP:
    def __init__(self, responses):
        self.responses = responses
        self.calls = []

    async def call(self, server, name, args=None, **kw):
        self.calls.append((server, name, dict(args or {})))
        return self.responses[name]


def tool_use(i, name, inp):
    return NS(type="tool_use", id=f"tu{i}", name=name, input=inp)


class FakeClaude:
    """Returns scripted assistant turns; records every request."""

    def __init__(self, turns):
        self.turns = list(turns)
        self.requests = []
        self.messages = self

    async def create(self, **kw):
        self.requests.append(kw)
        content = self.turns.pop(0)
        stop = "tool_use" if any(b.type == "tool_use" for b in content) else "end_turn"
        return NS(content=content, stop_reason=stop,
                  usage=NS(input_tokens=100, output_tokens=20, cache_read_input_tokens=0))


REQ = NightRequest(date=dt.date(2026, 12, 20), area="Indiranagar", area_lat=12.9719, area_lng=77.6412,
                   party_size=2, budget_inr=2500, time_window=TimeWindow(start=dt.time(9), end=dt.time(23)),
                   vibe=["brunch"])


def on_sale_show():
    for g in fx("scenes_shows")["eventShowListing"]["dateGroupedEventShow"]:
        for s in g["eventShow"]:
            if s["status"].endswith("ON_SALE") and s["tickets"]:
                return s


async def test_scenes_specialist_end_to_end():
    s = on_sale_show()
    mcp = FakeMCP({"discover_events": fx("scenes_discover"), "list_event_shows": fx("scenes_shows")})
    claude = FakeClaude([
        [tool_use(1, "discover_events", {}), tool_use(2, "create_event_cart", {"eventId": "x"})],
        [tool_use(3, "list_event_shows", {"eventId": s["eventId"]})],
        [tool_use(4, sp.SUBMIT, {"picks": [
            {"event_id": s["eventId"], "show_id": s["id"], "ticket_id": s["tickets"][1]["id"]},
            {"event_id": s["eventId"], "show_id": "made-up", "ticket_id": "1"}]})],
    ])
    res = await sp.run_specialist("scenes", REQ, mcp, claude, model="fake")

    # injected area coords; the write tool never reached the server
    assert all(c[2]["latitude"] == 12.9719 and c[2]["longitude"] == 77.6412 for c in mcp.calls)
    assert [c[1] for c in mcp.calls] == ["discover_events", "list_event_shows"]
    # the model never saw lat/lng, addressId or a write tool in its toolset
    names = {t["name"] for t in claude.requests[0]["tools"]}
    assert "create_event_cart" not in names and "get_saved_locations" not in names and sp.SUBMIT in names
    for t in claude.requests[0]["tools"]:
        assert not {"latitude", "longitude", "addressId"} & set(t["input_schema"].get("properties", {})) \
            or t["name"] == sp.SUBMIT
    # hydrated from evidence; the hallucinated show is rejected
    assert len(res.options) == 1 and res.options[0].price_per_person == int(
        s["tickets"][1]["price"]["discountedPrice"]["units"])
    assert res.rejected == ["show made-up of event " + s["eventId"]]
    assert res.tool_calls == 3 and res.input_tokens == 300


async def test_food_specialist_injects_address_and_never_shows_it():
    it = next(i for i in fx("food_search_menu")["items"] if i["inStock"])
    mcp = FakeMCP({"search_menu": fx("food_search_menu")})
    claude = FakeClaude([
        [tool_use(1, "search_menu", {"query": "brownie", "addressId": "LLM-GUESS"})],
        [tool_use(2, sp.SUBMIT, {"picks": [{"restaurant_id": it["restaurant_id"],
                                           "items": [{"menu_item_id": it["menu_item_id"]}]}]})],
    ])
    res = await sp.run_specialist("food", REQ, mcp, claude, model="fake", ctx={"address_id": "REAL-ADDR"})
    assert mcp.calls[0][2]["addressId"] == "REAL-ADDR"            # code wins over anything the LLM sends
    assert "REAL-ADDR" not in json.dumps([str(r) for r in claude.requests])
    assert res.options[0].est_total == it["price"]


async def test_invalid_submit_is_retried_then_accepted():
    mcp = FakeMCP({})
    claude = FakeClaude([
        [tool_use(1, sp.SUBMIT, {"picks": "not-a-list"})],
        [NS(type="text", text="done")],
        [tool_use(2, sp.SUBMIT, {"picks": [], "notes": "nothing on that date"})],
    ])
    res = await sp.run_specialist("dineout", REQ, mcp, claude, model="fake")
    assert res.options == [] and res.notes == "nothing on that date" and len(claude.requests) == 3


async def test_no_submit_gives_empty_result():
    claude = FakeClaude([[NS(type="text", text="hmm")]] * sp.MAX_ROUNDS)
    res = await sp.run_specialist("instamart", REQ, FakeMCP({}), claude, model="fake", ctx={"address_id": "a"})
    assert res.options == [] and "did not submit" in res.notes


def test_compact_drops_media_and_caps():
    out = sp.compact({"imageUrl": "x", "items": list(range(50)), "s": "a" * 1000})
    d = json.loads(out)
    assert "imageUrl" not in d and len(d["items"]) == 15 and len(d["s"]) == 301
