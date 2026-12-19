"""Two-line 'why this plan' per plan. Groq writes (one request for all plans) only if every number it uses
is in the plan; otherwise, or without Groq, a template built from the plan object."""

from __future__ import annotations

import datetime as dt
import json
import re

from core.llm import LLMUnavailable
from core.schemas import Plan

_NUM = re.compile(r"\d[\d,]*(?:[.:]\d+)?")


def _clock(t: dt.datetime) -> str:
    return t.strftime("%I:%M %p").lstrip("0")


def plan_title(plan: Plan) -> str:
    if plan.event:
        return plan.event.title
    return f"Dinner at {plan.table.name}" if plan.table else "Dessert and breakfast"


def template_why(plan: Plan) -> str:
    e = plan.event
    parts = [f"{e.title} at {e.venue or 'the venue'}, {_clock(e.start)}"] if e else []
    if plan.table and plan.slot:
        dist = f", {plan.travel_km:.1f} km away" if plan.travel_km is not None else ""
        if e:
            when = "before" if plan.slot.time < e.start else "after"
            parts.append(f"dinner at {plan.table.name} {when} the show ({_clock(plan.slot.time)}{dist})")
        else:
            parts.append(f"Dinner at {plan.table.name} at {_clock(plan.slot.time)}{dist}")
    if plan.dessert:
        parts.append(f"dessert from {plan.dessert.restaurant} when you get home")
    return "; ".join(parts) + f". Breakfast is sorted for tomorrow, and ₹{plan.slack:,} stays under budget."


def _allowed(plan: Plan) -> set[str]:
    nums: set[str] = set()

    def add_time(t: dt.datetime | None):
        if t is None:
            return
        h12 = t.hour % 12 or 12
        nums.update({f"{h12}:{t.minute:02d}", f"{t.hour}:{t.minute:02d}", f"{t.hour:02d}:{t.minute:02d}"})
        if t.minute == 0:
            nums.update({str(h12), str(t.hour)})

    for c in plan.costs:
        nums.add(str(c.amount))
    nums.update({str(plan.total), str(plan.slack), str(plan.budget), str(plan.basket.total), str(plan.party_size)})
    for item in plan.timeline:
        add_time(item.start)
        add_time(item.end)
    if plan.travel_km is not None:
        nums.update({f"{plan.travel_km:.1f}", f"{plan.travel_km:g}", f"{plan.travel_km:.2f}"})
    names = [plan.event.title, plan.event.venue, plan.event.ticket_name] if plan.event else []
    if plan.table:
        names.append(plan.table.name)
    if plan.dessert:
        names += [plan.dessert.restaurant] + [i.name for i in plan.dessert.items]
    for n in names:
        nums.update(m.replace(",", "") for m in _NUM.findall(n or ""))
    return nums


def numbers_ok(text: str, plan: Plan) -> bool:
    allowed = _allowed(plan)
    return all(tok.replace(",", "") in allowed for tok in _NUM.findall(text))


def _facts(plan: Plan) -> dict:
    e = plan.event
    return {"event": e.title if e else None, "venue": e.venue if e else None,
            "event_time": _clock(e.start) if e else None,
            "dinner": plan.table.name if plan.table else None,
            "dinner_time": _clock(plan.slot.time) if plan.slot else None, "dinner_km": plan.travel_km,
            "dessert": plan.dessert.restaurant if plan.dessert else None,
            "total_inr": plan.total, "under_budget_inr": plan.slack}


_SYSTEM = ("You write a short, warm 'why this plan' line (max 2 sentences, under 220 characters) for each evening "
           "plan. Use ONLY the facts given; do not add prices, times, distances or other numbers that aren't in them. "
           'Return JSON: {"why": ["line for plan 1", "line for plan 2", ...]} in the same order.')


async def narrate(plans: list[Plan], client, models: list[str]) -> list[Plan]:
    lines: list = []
    if client is not None and plans:
        try:
            out = await client.complete_json(models, _SYSTEM, json.dumps([_facts(p) for p in plans], ensure_ascii=False),
                                             max_tokens=1200)
            lines = out.get("why") if isinstance(out.get("why"), list) else []
        except LLMUnavailable:
            lines = []
    for i, p in enumerate(plans):
        text = lines[i] if i < len(lines) else None
        ok = isinstance(text, str) and 0 < len(text) <= 300 and numbers_ok(text, p)
        p.why = text.strip() if ok else template_why(p)
    return plans
