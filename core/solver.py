"""Deterministic plan solver: time fit, budget fit, distance, ranking. Pure functions, no LLM.

Rules (docs/spec.md Phase 4): dinner ends >= 30 min before the event or starts >= 15 min after it; dinner
within max_dinner_distance_km of the venue; dessert arrives when you get home; the morning basket is always
included; total incl. basket <= budget; when over, dessert goes before dinner, the basket never goes.
The event is optional: if none fits (or none is wanted), the evening is dinner near the area + dessert + basket.
Rank: completeness -> travel in whole-km bands -> vibe match -> exact travel -> money left.
"""

from __future__ import annotations

import datetime as dt
import math

from core.finders.base import keyword_score
from core.hydrate import haversine_km
from core.schemas import (CostLine, DeliveryOption, EventOption, MorningBasket, NightRequest, NoPlan, Plan,
                          PlanResult, TableOption, TableSlot, TimelineItem)

MAX_PLANS = 3
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))


def _min(n: float) -> dt.timedelta:
    return dt.timedelta(minutes=n)


def event_end(event: EventOption, cfg: dict) -> dt.datetime:
    return event.end or event.start + _min(cfg.get("event_default_min", 120))


def pick_slot(table: TableOption, event: EventOption, cfg: dict) -> TableSlot | None:
    dur = _min(cfg.get("dinner_duration_min", 90))
    latest_end = event.start - _min(cfg.get("dinner_gap_before_event_min", 30))
    pre = [s for s in table.slots if s.time + dur <= latest_end]
    if pre:
        return max(pre, key=lambda s: s.time)
    earliest = event_end(event, cfg) + _min(cfg.get("dinner_gap_after_event_min", 15))
    post = [s for s in table.slots if s.time >= earliest]
    return min(post, key=lambda s: s.time) if post else None


def dinner_distance_km(table: TableOption, event: EventOption) -> tuple[float | None, bool]:
    """(km from the venue, estimated?) — falls back to the restaurant's distance from the area."""
    if None not in (table.lat, table.lng, event.lat, event.lng):
        return round(haversine_km((table.lat, table.lng), (event.lat, event.lng)), 2), False
    if table.search_origin is not None and table.search_origin != origin_key(event.lat, event.lng):
        return math.inf, True   # its distance was measured from a different venue: not usable for this event
    return table.distance_km_from_area, True


def origin_key(lat: float | None, lng: float | None) -> str | None:
    return None if None in (lat, lng) else f"{lat},{lng}"


def _best_deal(slot: TableSlot):
    return min(slot.deals, key=lambda d: (-d.discount_pct, d.booking_price)) if slot.deals else None


def costs_for(req: NightRequest, event: EventOption | None, table: TableOption | None, slot: TableSlot | None,
              dessert: DeliveryOption | None, basket: MorningBasket) -> list[CostLine]:
    out = [CostLine(server="scenes", label=f"{event.ticket_name or 'Tickets'} × {req.party_size}",
                    amount=event.price_per_person * req.party_size, sources=event.sources)] if event else []
    if table and slot:
        deal = _best_deal(slot)
        out.append(CostLine(server="dineout", label=(f"Table booking fee: {deal.title} (the discount applies to the bill and isn't counted here)"
                                   if deal else "Table (no deal)"),
                            amount=deal.booking_price if deal else 0, sources=table.sources))
        if table.cost_for_two:
            out.append(CostLine(server="dineout", label=f"Dinner (cost for two × {math.ceil(req.party_size / 2)})",
                                amount=table.cost_for_two * math.ceil(req.party_size / 2), estimate=True,
                                sources=table.sources))
    if dessert:
        out.append(CostLine(server="food", label=f"Dessert from {dessert.restaurant} (before fees)",
                            amount=dessert.est_total, estimate=True, sources=dessert.sources))
    out.append(CostLine(server="instamart", label="Breakfast basket", amount=basket.total, sources=basket.sources))
    return out


def _timeline(event, table, slot, dessert, basket, req, cfg) -> list[TimelineItem]:
    items = []
    home_from = None
    if event is not None:
        items.append(TimelineItem(kind="event", start=event.start, end=event.end, title=event.title, server="scenes"))
        home_from = event_end(event, cfg)
    if table and slot:
        dinner_end = slot.time + _min(cfg.get("dinner_duration_min", 90))
        items.append(TimelineItem(kind="dinner", start=slot.time, end=dinner_end, title=table.name, server="dineout"))
        home_from = max(home_from, dinner_end) if home_from else dinner_end
    if home_from is None:   # nothing out tonight: dessert at the usual dinner time
        h, m = (int(x) for x in str(cfg.get("dinner_default_time", "20:00")).split(":"))
        home_from = dt.datetime.combine(req.date, dt.time(h, m), IST) - _min(cfg.get("travel_buffer_min", 20))
    if dessert:
        items.append(TimelineItem(kind="dessert", start=home_from + _min(cfg.get("travel_buffer_min", 20)),
                                  title=dessert.restaurant, server="food"))
    morning = dt.datetime.combine(req.date + dt.timedelta(days=1), basket.delivery_window.start, home_from.tzinfo)
    items.append(TimelineItem(kind="breakfast", start=morning, title="Breakfast basket", server="instamart"))
    return sorted(items, key=lambda i: i.start)


def pick_free_slot(table: TableOption, req: NightRequest, cfg: dict) -> TableSlot | None:
    """No event to fit around: the slot in the time window nearest the usual dinner time."""
    h, m = (int(x) for x in str(cfg.get("dinner_default_time", "20:00")).split(":"))
    target = h * 60 + m
    ok = [s for s in table.slots if s.time.date() == req.date
          and req.time_window.start <= s.time.time() <= req.time_window.end]
    return min(ok, key=lambda s: (abs(s.time.hour * 60 + s.time.minute - target), s.time)) if ok else None


def _dinners(req: NightRequest, ev: EventOption | None, tables: list[TableOption], cfg: dict) -> list[tuple]:
    """(table, slot, km, distance flag or None) for every table that fits in time and distance."""
    max_km = float(cfg.get("max_dinner_distance_km", 2.0))
    out = []
    for t in tables if req.want_dinner else []:
        if ev is not None:
            slot = pick_slot(t, ev, cfg)
            km, est = dinner_distance_km(t, ev)
        else:   # without a venue, only restaurants measured from the requested area are comparable
            slot = pick_free_slot(t, req, cfg)
            km, est = (t.distance_km_from_area, False) if t.search_origin is None else (math.inf, True)
        if slot and (km is None or km <= max_km):
            out.append((t, slot, km, "distance unknown" if km is None else ("distance estimated" if est else None)))
    return out


def _plans_for(req, ev, tables, desserts, basket, cfg, vibe, base_flags) -> list[tuple[tuple, Plan]]:
    ev_km = (round(haversine_km((req.area_lat, req.area_lng), (ev.lat, ev.lng)), 2)
             if ev is not None and None not in (ev.lat, ev.lng) else None)
    fitting = _dinners(req, ev, tables, cfg)
    sweets = (desserts if req.want_dessert else []) + [None]
    out = []
    for t, slot, km, dist_flag in fitting + [(None, None, None, None)]:
        for d in sweets:
            costs = costs_for(req, ev, t, slot, d, basket)
            total = sum(c.amount for c in costs)
            if total > req.budget_inr:
                continue
            flags = list(base_flags)
            if req.want_dinner and t is None:
                flags.append("dinner dropped to fit budget" if fitting else "no table fits")
            if t is not None and not t.cost_for_two:
                flags.append("dinner cost unknown")
            if req.want_dessert and d is None:
                flags.append("dessert dropped to fit budget" if desserts else "no dessert found")
            if dist_flag:
                flags.append(dist_flag)
            if not basket.meets_min_order:
                flags.append(f"basket below ₹{basket.min_order} minimum")
            complete = 2 * (t is not None or not req.want_dinner) + (d is not None or not req.want_dessert)
            plan = Plan(event=ev, table=t, slot=slot, dessert=d, basket=basket,
                        timeline=_timeline(ev, t, slot, d, basket, req, cfg), costs=costs, total=total,
                        budget=req.budget_inr, slack=req.budget_inr - total, party_size=req.party_size, area=req.area,
                        travel_km=km, event_km=ev_km, vibe_score=vibe, flags=flags)
            travel = (ev_km if ev_km is not None else (5 if ev is not None else 0)) + (km if km is not None else 0)
            out.append(((-complete, math.floor(travel), -vibe, travel, -plan.slack), plan))
    return out


def _top(candidates: list[tuple[tuple, Plan]], key) -> list[Plan]:
    candidates.sort(key=lambda kp: kp[0])
    plans, seen = [], set()
    for _, p in candidates:
        if key(p) not in seen:
            seen.add(key(p))
            plans.append(p)
        if len(plans) == MAX_PLANS:
            break
    return plans


def solve(req: NightRequest, events: list[EventOption], tables: list[TableOption], desserts: list[DeliveryOption],
          basket: MorningBasket | None, cfg: dict, vibe_scores: dict[str, float] | None = None) -> PlanResult:
    if basket is None:
        return PlanResult(no_plan=NoPlan(reason="no_basket", detail="The breakfast basket couldn't be built."))
    event_plans = []
    for ev in events if req.want_event else []:
        vibe = (vibe_scores or {}).get(ev.id, keyword_score(ev.title, req.vibe))
        event_plans += _plans_for(req, ev, tables, desserts, basket, cfg, vibe, [])
    if event_plans:   # an event that fits always beats an evening without one
        return PlanResult(plans=_top(event_plans, key=lambda p: p.event.id))
    flags = [] if not req.want_event else (["no event fits"] if events else ["no event found"])
    # without an event, dinner is the evening: a fallback that drops it too isn't a night out
    free = [(k, p) for k, p in _plans_for(req, None, tables, desserts, basket, cfg, 0.0, flags)
            if p.table is not None or not req.want_dinner]
    if free:
        return PlanResult(plans=_top(free, key=lambda p: p.table.restaurant_id if p.table else ""))
    if req.want_event and not events:
        return PlanResult(no_plan=NoPlan(reason="no_events", detail="No event on that date and time had tickets, "
                                                                    "and dinner and breakfast alone didn't fit either."))
    return PlanResult(no_plan=NoPlan(reason="over_budget",
                                     detail=f"Even the cheapest option plus breakfast is over ₹{req.budget_inr}."))
