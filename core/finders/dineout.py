"""Dineout: search by cuisine (or area), keep nearby, open details + slots for the best few."""

from __future__ import annotations

import asyncio

from core.finders.base import Caller, keyword_score
from core.hydrate import from_epoch, km
from core.schemas import NightRequest, TablePick, TableSelection

MAX_QUERIES = 2
MAX_TO_OPEN = 6
MAX_PICKS = 4


def _rating(row: dict) -> float:
    v = row.get("avgRating") or (row.get("rating") or {}).get("value")
    try:
        return float(v)
    except (TypeError, ValueError):
        return 0.0


def _has_evening_slot(slots: dict | None, req: NightRequest) -> bool:
    for s in (slots or {}).get("slots") or []:
        t = from_epoch(s.get("reservationTime"))
        if (t and t.date() == req.date and req.time_window.start <= t.time() <= req.time_window.end
                and s.get("availableInventory") != 0):
            return True
    return False


async def find_tables(req: NightRequest, caller: Caller, cfg: dict) -> TableSelection:
    queries = req.dinner_prefs[:MAX_QUERIES] or [req.area]
    results = await asyncio.gather(*(caller.call("search_restaurants_dineout", {"query": q, "limit": 15})
                                     for q in queries))
    rows: dict[str, dict] = {}
    for data in results:
        for r in (data or {}).get("restaurants") or []:
            if r.get("id"):
                rows.setdefault(str(r["id"]), r)
    limit = float(cfg.get("max_dinner_distance_km", 2.0)) + 1   # venue not known yet; the solver enforces the real limit
    near = [r for r in rows.values() if (km(r.get("distance")) or 0) <= limit]
    wants = req.dinner_prefs
    near.sort(key=lambda r: (-keyword_score(" ".join(r.get("cuisine") or r.get("cuisines") or []) + " " + (r.get("name") or ""), wants),
                             -_rating(r), km(r.get("distance")) or 99))
    near = near[:MAX_TO_OPEN]
    ids = [str(r["id"]) for r in near]
    await asyncio.gather(*(caller.call("get_restaurant_details", {"restaurantId": i}) for i in ids))
    slots = await asyncio.gather(*(caller.call("get_available_slots", {"restaurantId": i, "date": req.date.isoformat()})
                                   for i in ids))
    picks = [TablePick(restaurant_id=i) for i, s in zip(ids, slots) if _has_evening_slot(s, req)]
    return TableSelection(picks=picks[:MAX_PICKS])
