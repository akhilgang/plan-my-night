"""Scenes: discover nearby events, keep ones on the date, pick a per-person ticket on sale."""

from __future__ import annotations

import asyncio
import datetime as dt
import re

from core.finders.base import Caller, keyword_score
from core.hydrate import from_epoch, from_iso_utc
from core.schemas import EventPick, EventSelection, NightRequest

ON_SALE = "ENTITIES_DISCOVERY_STATE_ON_SALE"
MAX_EVENTS_TO_OPEN = 6
MAX_PICKS = 3
_SPECIAL_TICKET = re.compile(r"kid|child|\(\d+\s*guests?\)|group|couple|table for", re.I)
_DATE = re.compile(r"(\d{1,2})\s+([A-Za-z]{3})")


def _row_may_include(row_date: str, day: dt.date) -> bool:
    """'Sat, 19 Dec' -> that day only; 'Sun, 06 Dec onwards' -> that day or later; unreadable -> keep."""
    m = _DATE.search(row_date or "")
    if not m:
        return True
    try:
        d = dt.datetime.strptime(f"{m.group(1)} {m.group(2)} {day.year}", "%d %b %Y").date()
    except ValueError:
        return True
    if d.month == 12 and day.month == 1:   # December row seen from a January request
        d = d.replace(year=day.year - 1)
    return d <= day if "onwards" in row_date.lower() else d == day


def _ticket(show: dict, party: int) -> dict | None:
    ok = [t for t in show.get("tickets") or []
          if t.get("status") == ON_SALE and (t.get("availableInventory") or 0) >= party]
    price = lambda t: float(((t.get("price") or {}).get("discountedPrice") or {}).get("units") or 1e9)  # noqa: E731
    plain = [t for t in ok if not _SPECIAL_TICKET.search(t.get("name") or "")]
    pool = plain or ok
    return min(pool, key=price) if pool else None


def _start(show: dict) -> dt.datetime | None:
    return from_epoch(show.get("show_time_unix")) or from_iso_utc((show.get("timeRange") or {}).get("startTime"))


async def find_events(req: NightRequest, caller: Caller, cfg: dict) -> EventSelection:
    data = await caller.call("discover_events", {}) or {}
    rows = [e for e in data.get("events") or [] if e.get("eventId") and _row_may_include(e.get("date", ""), req.date)]
    rows.sort(key=lambda e: -keyword_score(e.get("eventName", ""), req.vibe))   # stable: Swiggy order breaks ties
    rows = rows[:MAX_EVENTS_TO_OPEN]
    listings = await asyncio.gather(*(caller.call("list_event_shows", {"eventId": str(e["eventId"])}) for e in rows))

    picks: list[EventPick] = []
    for row, listing in zip(rows, listings):
        shows = [s for g in ((listing or {}).get("eventShowListing") or {}).get("dateGroupedEventShow") or []
                 for s in g.get("eventShow") or []]
        best = None
        for s in shows:
            start = _start(s)
            if (s.get("status") != ON_SALE or start is None or start.date() != req.date
                    or not (req.time_window.start <= start.time() <= req.time_window.end)):
                continue
            t = _ticket(s, req.party_size)
            if t and (best is None or start < best[0]):
                best = (start, s, t)
        if best:
            _, s, t = best
            picks.append(EventPick(event_id=str(s.get("eventId") or row["eventId"]), show_id=str(s["id"]),
                                   ticket_id=str(t["id"])))
        if len(picks) == MAX_PICKS:
            break
    return EventSelection(picks=picks)
