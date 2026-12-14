"""Evidence: every tool result a specialist saw during one run, keyed by call id.

Hydrators read numbers ONLY from here, so every price/time/ETA shown traces back to a call.
Indexers know where each server keeps its IDs (verified against live responses, 2026-12).
"""

from __future__ import annotations

import itertools
from dataclasses import dataclass, field
from typing import Any, Iterator


@dataclass
class Record:
    call_id: str
    server: str
    tool: str
    args: dict
    data: Any


@dataclass
class Evidence:
    server: str
    records: list[Record] = field(default_factory=list)
    _n: Iterator[int] = field(default_factory=lambda: itertools.count(1), repr=False)

    def add(self, tool: str, args: dict, data: Any) -> str:
        cid = f"{self.server}:{tool}#{next(self._n)}"
        self.records.append(Record(cid, self.server, tool, args, data))
        return cid

    def by_tool(self, *tools: str) -> Iterator[Record]:
        return (r for r in self.records if r.tool in tools)

    # ---------------------------------------------------------------- scenes

    def scenes_shows(self) -> Iterator[tuple[Record, dict, dict]]:
        """(record, show, listing) for every show in list_event_shows / get_event_venue_info."""
        for r in self.by_tool("list_event_shows", "get_event_venue_info"):
            listing = (r.data or {}).get("eventShowListing") or {}
            for g in listing.get("dateGroupedEventShow") or []:
                for show in g.get("eventShow") or []:
                    yield r, show, listing

    def scenes_event_meta(self, event_id: str) -> tuple[Record | None, dict]:
        """Best metadata for an event: get_event_details first, then discover/collection/search rows."""
        for r in self.by_tool("get_event_details"):
            if str((r.data or {}).get("eventId")) == event_id:
                return r, r.data
        for r in self.by_tool("discover_events", "get_events_collection", "search_events"):
            rows = (r.data or {}).get("events") or (r.data or {}).get("suggestions") or []
            for e in rows:
                if str(e.get("eventId")) == event_id:
                    return r, e
        return None, {}

    # ---------------------------------------------------------------- dineout

    def dineout_restaurant(self, rid: str) -> tuple[list[str], dict, dict | None]:
        """(source ids, merged search+details row, details payload or None)."""
        srcs, row, details = [], {}, None
        for r in self.by_tool("search_restaurants_dineout"):
            for x in (r.data or {}).get("restaurants") or []:
                if str(x.get("id")) == rid:
                    row.update(x)
                    srcs.append(r.call_id)
        for r in self.by_tool("get_restaurant_details"):
            if str((r.data or {}).get("restaurantId")) == rid:
                details = r.data
                row.update((r.data or {}).get("restaurant") or {})
                srcs.append(r.call_id)
        return srcs, row, details

    def dineout_slots(self, rid: str) -> tuple[Record | None, list[dict]]:
        for r in self.by_tool("get_available_slots"):
            if str((r.data or {}).get("restaurantId")) == rid:
                return r, (r.data or {}).get("slots") or []
        return None, []

    # ---------------------------------------------------------------- food

    def food_item(self, menu_item_id: str) -> tuple[Record | None, dict, dict]:
        """(record, item normalised to search_menu keys, restaurant row if from a menu)."""
        for r in self.by_tool("search_menu"):
            for it in (r.data or {}).get("items") or []:
                if str(it.get("menu_item_id")) == menu_item_id:
                    return r, it, {}
        for r in self.by_tool("get_restaurant_menu"):
            rest = (r.data or {}).get("restaurant") or {}
            for c in (r.data or {}).get("categories") or []:
                for it in c.get("items") or []:
                    if str(it.get("id")) == menu_item_id:
                        norm = {**it, "menu_item_id": it.get("id"), "restaurant_id": rest.get("id"),
                                "restaurant_name": rest.get("name"), "deliveryTimeMinutes": rest.get("deliveryTime")}
                        return r, norm, rest
        return None, {}, {}

    def food_restaurant(self, rid: str) -> tuple[list[str], dict]:
        srcs, row = [], {}
        for r in self.by_tool("search_restaurants"):
            for x in (r.data or {}).get("restaurants") or []:
                if str(x.get("id")) == rid:
                    row.update(x)
                    srcs.append(r.call_id)
        for r in self.by_tool("get_restaurant_menu"):
            rest = (r.data or {}).get("restaurant") or {}
            if str(rest.get("id")) == rid:
                row.setdefault("name", rest.get("name"))
                row.setdefault("deliveryTimeMinutes", rest.get("deliveryTime"))
                row.setdefault("isOpen", rest.get("isOpen"))
                srcs.append(r.call_id)
        return srcs, row

    # ---------------------------------------------------------------- instamart

    def im_variation(self, spin_id: str) -> tuple[Record | None, dict, dict]:
        """(record, variation, parent product) from search_products / your_go_to_items."""
        for r in self.by_tool("search_products", "your_go_to_items"):
            d = r.data or {}
            for p in (d.get("products") or []) + (d.get("similarProducts") or []):
                for v in p.get("variations") or []:
                    if str(v.get("spinId")) == spin_id:
                        return r, v, p
        return None, {}, {}
