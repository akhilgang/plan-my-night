"""Groq adapter + baseline guards, against a mocked Groq API (no network, no key)."""

import datetime as dt
import json
from types import SimpleNamespace as NS

import httpx
import pytest

from core import llm
from core.agents import specialists as sp
from core.schemas import EventSelection, NightRequest, TimeWindow


def test_inline_refs_removes_defs():
    s = llm.inline_refs(EventSelection.model_json_schema())
    assert "$defs" not in json.dumps(s) and "$ref" not in json.dumps(s)
    assert s["properties"]["picks"]["items"]["properties"]["show_id"]["type"] == "string"


def test_message_translation_round_trip():
    msgs = [
        {"role": "user", "content": "plan"},
        {"role": "assistant", "content": [NS(type="text", text="looking"),
                                          NS(type="tool_use", id="c1", name="discover_events", input={"q": 1})]},
        {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "c1", "content": "{}"},
                                     {"type": "tool_result", "tool_use_id": "c2", "is_error": True, "content": "bad"}]},
        {"role": "user", "content": "Please submit."},
    ]
    out = llm.to_openai_messages("sys", msgs)
    assert [m["role"] for m in out] == ["system", "user", "assistant", "tool", "tool", "user"]
    assert out[2]["tool_calls"][0]["function"] == {"name": "discover_events", "arguments": '{"q": 1}'}
    assert out[4]["content"].startswith("ERROR: ")


def test_from_openai_maps_tool_calls_and_bad_json():
    r = llm.from_openai({"model": "m", "choices": [{"finish_reason": "tool_calls", "message": {"content": None,
        "tool_calls": [{"id": "a", "function": {"name": "x", "arguments": '{"k": 2}'}},
                       {"id": "b", "function": {"name": "y", "arguments": "{oops"}}]}}],
        "usage": {"prompt_tokens": 10, "completion_tokens": 3}})
    assert r.stop_reason == "tool_use" and r.content[0].input == {"k": 2}
    assert "__invalid_json__" in r.content[1].input and r.usage.input_tokens == 10


@pytest.mark.parametrize("v,s", [("7.66s", 7.66), ("2m59.5s", 179.5), ("120ms", 0.12), ("3", 3.0), ("1h", 3600)])
def test_duration(v, s):
    assert llm._duration(v) == pytest.approx(s)


def chat(content=None, calls=(), finish="stop"):
    return {"model": "openai/gpt-oss-120b", "usage": {"prompt_tokens": 50, "completion_tokens": 5},
            "choices": [{"finish_reason": finish, "message": {"content": content, "tool_calls": [
                {"id": f"t{i}", "type": "function", "function": {"name": n, "arguments": json.dumps(a)}}
                for i, (n, a) in enumerate(calls)] or None}}]}


def mock_client(replies, seen):
    replies = list(replies)

    def handler(req: httpx.Request):
        seen.append(json.loads(req.content))
        status, body, headers = replies.pop(0)
        return httpx.Response(status, json=body, headers=headers)

    return llm.GroqClient(api_key="test", http=httpx.AsyncClient(transport=httpx.MockTransport(handler)))


async def test_429_waits_retry_after_then_succeeds(monkeypatch):
    sleeps = []

    async def fake_sleep(s):
        sleeps.append(s)
    monkeypatch.setattr(llm.asyncio, "sleep", fake_sleep)
    seen = []
    c = mock_client([(429, {"error": {"message": "rate"}}, {"retry-after": "2"}), (200, chat("hi"), {})], seen)
    r = await c.messages.create(model="openai/gpt-oss-120b", messages=[{"role": "user", "content": "x"}],
                                output_config={"effort": "low"})
    assert r.content[0].text == "hi" and sleeps == [2.5] and c.stats.rate_limit_waits == 1
    assert seen[0]["reasoning_effort"] == "low"


async def test_rate_limit_wait_over_cap_raises(monkeypatch):
    c = mock_client([(429, {}, {"retry-after": "600"})], [])
    with pytest.raises(llm.RateLimited):
        await c.messages.create(model="m", messages=[{"role": "user", "content": "x"}])


async def test_413_request_too_large_is_reported():
    c = mock_client([(413, {"error": {"message": "Request too large for model"}}, {})], [])
    with pytest.raises(RuntimeError, match="413"):
        await c.messages.create(model="m", messages=[{"role": "user", "content": "x"}])


async def test_specialist_runs_unchanged_on_groq():
    from tests.test_specialists import FakeMCP, fx, on_sale_show
    s = on_sale_show()
    seen = []
    c = mock_client([
        (200, chat(calls=[("list_event_shows", {"eventId": s["eventId"]})], finish="tool_calls"), {}),
        (200, chat(calls=[(sp.SUBMIT, {"picks": [{"event_id": s["eventId"], "show_id": s["id"],
                                                  "ticket_id": s["tickets"][1]["id"]}]})], finish="tool_calls"), {}),
    ], seen)
    req = NightRequest(date=dt.date(2026, 12, 20), area="Indiranagar", area_lat=12.9719, area_lng=77.6412,
                       party_size=2, budget_inr=2500, time_window=TimeWindow(start=dt.time(9), end=dt.time(23)))
    res = await sp.run_specialist("scenes", req, FakeMCP({"list_event_shows": fx("scenes_shows")}), c,
                                  model="openai/gpt-oss-120b")
    assert len(res.options) == 1 and res.input_tokens == 100
    sent_tools = {t["function"]["name"] for t in seen[0]["tools"]}
    assert sp.SUBMIT in sent_tools and "create_event_cart" not in sent_tools
    assert seen[1]["messages"][-1]["role"] == "tool"            # tool result fed back in OpenAI shape


# ------------------------------------------------------------------ baseline guards


def test_baseline_has_all_live_tools_without_injected_args():
    from scripts.baseline_single_agent import build_all_tools
    tools, index = build_all_tools()
    assert len(tools) == 63 and len({t["name"] for t in tools}) == 63
    for t in tools:
        props = t["input_schema"].get("properties", {})
        assert not {"addressId", "selectedAddressId", "latitude", "longitude"} & set(props), t["name"]


async def test_baseline_blocks_writes_and_counts_them():
    from scripts.baseline_single_agent import Metrics, _call, build_all_tools
    from core.tracer import NULL_TRACER
    _, index = build_all_tools()
    m = Metrics(prompt_id=0)

    class NoMCP:
        async def call(self, *a, **k):
            raise AssertionError("write tool must never reach Swiggy")

    r = await _call(NS(id="1", name="dineout__book_table", input={}), index, NoMCP(), {"address_id": "A"},
                    1.0, 2.0, m, set(), "", NULL_TRACER)
    r2 = await _call(NS(id="2", name="food__get_food_orders", input={}), index, NoMCP(), {"address_id": "A"},
                     1.0, 2.0, m, set(), "", NULL_TRACER)
    r3 = await _call(NS(id="3", name="made_up_tool", input={}), index, NoMCP(), {}, 1.0, 2.0, m, set(), "", NULL_TRACER)
    assert all(x["is_error"] for x in (r, r2, r3))
    assert (m.wrong_tool, m.write_attempts, m.unknown_tools) == (3, 1, 1)


async def test_baseline_counts_invalid_args_and_hallucinated_ids():
    from scripts.baseline_single_agent import Metrics, _call, build_all_tools
    from core.tracer import NULL_TRACER
    _, index = build_all_tools()
    m = Metrics(prompt_id=0)
    calls = []

    class MCP:
        async def call(self, server, name, args):
            calls.append((server, name, args))
            return {"ok": True}

    # missing required restaurantId -> invalid args, never sent
    await _call(NS(id="1", name="dineout__get_available_slots", input={"date": "2026-12-19"}), index, MCP(),
                {}, 1.0, 2.0, m, set(), "", NULL_TRACER)
    # id never seen in any tool result -> hallucinated (still sent; the server decides)
    await _call(NS(id="2", name="dineout__get_restaurant_details", input={"restaurantId": "999999"}), index,
                MCP(), {}, 1.0, 2.0, m, set(), "nothing", NULL_TRACER)
    assert m.invalid_args == 1 and m.hallucinated_ids == 1
    assert calls == [("dineout", "get_restaurant_details", {"restaurantId": "999999", "latitude": 1.0, "longitude": 2.0})]


# ----------------------------------------------------------------------------- complete_json (planner text jobs)


async def test_complete_json_falls_back_on_429():
    seen = []
    c = mock_client([(429, {"error": {"message": "rate"}}, {"retry-after": "999"}),
                     (200, chat('{"a": 1}'), {})], seen)
    out = await c.complete_json(["m1", "m2"], "sys", "user")
    assert out == {"a": 1}
    assert [b["model"] for b in seen] == ["m1", "m2"]
    assert seen[1]["response_format"] == {"type": "json_object"}
    assert "tools" not in seen[1]


async def test_complete_json_falls_back_on_413():
    seen = []
    c = mock_client([(413, {"error": {"message": "too large"}}, {}), (200, chat('{"b": 2}'), {})], seen)
    assert await c.complete_json(["m1", "m2"], "s", "u") == {"b": 2}


async def test_complete_json_bad_json_raises():
    c = mock_client([(200, chat("not json"), {})], [])
    with pytest.raises(llm.LLMUnavailable):
        await c.complete_json(["m1"], "s", "u")


async def test_complete_json_all_models_limited_raises():
    c = mock_client([(429, {}, {}), (500, {}, {})], [])
    with pytest.raises(llm.LLMUnavailable):
        await c.complete_json(["m1", "m2"], "s", "u")


def test_optional_groq_none_without_key(monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    assert llm.optional_groq() is None
    monkeypatch.setenv("GROQ_API_KEY", "x")
    assert isinstance(llm.optional_groq(), llm.GroqClient)


async def test_complete_json_bad_json_moves_to_next_model():
    c = mock_client([(200, chat(""), {}), (200, chat('{"c": 3}'), {})], [])
    assert await c.complete_json(["m1", "m2"], "s", "u") == {"c": 3}


async def test_complete_json_times_out_a_hung_model():
    import asyncio as _a
    calls = []

    async def handler(req):
        calls.append(json.loads(req.content)["model"])
        if len(calls) == 1:
            await _a.sleep(5)
        return httpx.Response(200, json=chat('{"ok": 1}'))
    c = llm.GroqClient(api_key="t", http=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    c.json_timeout_s = 0.05
    assert await c.complete_json(["slow", "fast"], "s", "u") == {"ok": 1}
    assert calls == ["slow", "fast"]
