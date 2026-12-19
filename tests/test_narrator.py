"""Why-lines: Groq text only if every number in it is in the plan; else a template."""

import json

import httpx

from core import llm
from core import narrator  # noqa: E402
from core.narrator import narrate, numbers_ok, template_why
from tests.test_solver import solve


def plan():
    return solve().plans[0]   # Comedy Night 20:00, Resto r1 18:00, slack 2450


def test_template_why_uses_plan_facts():
    p = plan()
    t = template_why(p)
    assert "Comedy Night" in t and "Resto r1" in t and f"₹{p.slack:,}" in t and "8:00 PM" in t
    assert numbers_ok(t, p)


def test_template_why_without_dinner_or_dessert():
    from tests.test_solver import req
    p = solve(r=req(want_dinner=False, want_dessert=False)).plans[0]
    t = template_why(p)
    assert "Comedy Night" in t and "dinner" not in t.lower() and numbers_ok(t, p)


def test_numbers_ok_rejects_invented_price():
    p = plan()
    assert not numbers_ok("Only ₹999 for the night", p)
    assert numbers_ok("Comedy at 8:00 PM, then home", p)
    assert numbers_ok("Comedy at 20:00 with ₹2,450 to spare for 2 people", p)
    assert not numbers_ok("Starts at 9 PM", p)


def groq(payload):
    def handler(req):
        return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(payload)}}]})
    return llm.GroqClient(api_key="t", http=httpx.AsyncClient(transport=httpx.MockTransport(handler)))


async def test_narrate_falls_back_per_plan():
    plans = [plan(), plan()]
    out = await narrate(plans, groq({"why": ["Laughs at 8:00 PM, dinner first.", "Costs ₹12345 in total."]}), ["m"])
    assert out[0].why == "Laughs at 8:00 PM, dinner first."
    assert out[1].why == template_why(plans[1])


async def test_narrate_bad_shape_uses_templates():
    plans = [plan()]
    out = await narrate(plans, groq({"lines": "nope"}), ["m"])
    assert out[0].why == template_why(plans[0])


async def test_narrate_no_client_uses_templates():
    plans = [plan()]
    out = await narrate(plans, None, ["m"])
    assert out[0].why == template_why(plans[0])


async def test_narrator_never_sees_internal_flags():
    from core.narrator import _facts
    from tests.test_solver import req
    p = solve(r=req(want_dinner=True), tables=[]).plans[0]
    assert "no table fits" in p.flags and "no table fits" not in json.dumps(_facts(p))


def test_template_for_plan_without_event():
    from tests.test_solver import at, req, solve, table
    p = solve(r=req(want_event=False), events=[], tables=[table(slots=(at(20),))]).plans[0]
    why = narrator.template_why(p)
    assert "Resto r1" in why and "8:00 PM" in why and numbers_ok(why, p)
    assert narrator.plan_title(p) == "Dinner at Resto r1"
