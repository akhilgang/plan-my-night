"""Deterministic hydrators: LLM selection (IDs) + Evidence -> typed options with real numbers.

No LLM here. Any id not found in the evidence is rejected (counted as a hallucinated id).
"""

from __future__ import annotations

import datetime as dt
import math
import re
import urllib.parse
from typing import Any

from core.evidence import Evidence
from core.schemas import (
    IST,
    BasketCategory,
    BasketLine,
    BasketSelection,
    CategoryPick,
    DealOption,
    DeliveryItem,
    DeliveryOption,
    DeliverySelection,
    EventOption,
    EventSelection,
    MorningBasket,
    NightRequest,
    TableOption,
    TableSelection,
    TableSlot,
    TimeWindow,
)

ON_SALE = "ENTITIES_DISCOVERY_STATE_ON_SALE"


# ----------------------------------------------------------------------------- parsing helpers


def inr(v: Any) -> int | None:
    """'₹1000 for two' -> 1000; {'units': '499'} -> 499; 328 -> 328."""
    if v is None:
        return None
    if isinstance(v, (int, float)):
        return int(round(v))
    if isinstance(v, dict) and "units" in v:
        return int(v["units"]) + (1 if int(v.get("nanos") or 0) >= 500_000_000 else 0)
    m = re.search(r"(\d[\d,]*)", str(v))
    return int(m.group(1).replace(",", "")) if m else None


def km(v: Any) -> float | None:
    if isinstance(v, (int, float)):
        return float(v)
    m = re.search(r"([\d.]+)\s*(k?m)", str(v or ""))
    if not m:
        return None
    x = float(m.group(1))
    return x if m.group(2) == "km" else x / 1000


def map_destination(url: str | None) -> tuple[float | None, float | None]:
    """Dineout puts the restaurant's own coordinates only in locationMapUrl's `destination`."""
    if not url:
        return None, None
    dest = urllib.parse.parse_qs(urllib.parse.urlparse(url).query).get("destination", [""])[0]
    try:
        lat, lng = (float(x) for x in dest.split(","))
        return lat, lng
    except ValueError:
        return None, None


def from_epoch(v: Any) -> dt.datetime | None:
    try:
        return dt.datetime.fromtimestamp(int(v), tz=IST)
    except (TypeError, ValueError):
        return None


def from_iso_utc(v: str | None) -> dt.datetime | None:
    if not v:
        return None
    return dt.datetime.fromisoformat(v.replace("Z", "+00:00")).astimezone(IST)


def haversine_km(a: tuple[float, float], b: tuple[float, float]) -> float:
    r = 6371.0
    la1, lo1, la2, lo2 = map(math.radians, (*a, *b))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 2 * r * math.asin(math.sqrt(h))


# ----------------------------------------------------------------------------- scenes


def hydrate_events(sel: EventSelection, ev: Evidence, req: NightRequest | None = None) -> tuple[list[EventOption], list[str]]:
    out, rejected = [], []
    shows = {str(s.get("id")): (r, s, listing) for r, s, listing in ev.scenes_shows()}
    for p in sel.picks:
        hit = shows.get(p.show_id)
        if not hit or str(hit[1].get("eventId")) != p.event_id:
            rejected.append(f"show {p.show_id} of event {p.event_id}")
            continue
        rec, show, listing = hit
        ticket = next((t for t in show.get("tickets") or [] if str(t.get("id")) == p.ticket_id), None)
        if ticket is None:
            rejected.append(f"ticket {p.ticket_id} on show {p.show_id}")
            continue
        if show.get("status") != ON_SALE or ticket.get("status") != ON_SALE or not ticket.get("availableInventory"):
            rejected.append(f"show {p.show_id}/ticket {p.ticket_id} not on sale")
            continue
        price = ticket.get("price") or {}
        meta_rec, meta = ev.scenes_event_meta(p.event_id)
        venue_id = str((show.get("venue") or {}).get("venueId") or meta.get("venueId") or "") or None
        vd = next((v for v in listing.get("venueDetails") or [] if str(v.get("id")) == venue_id), {})
        ll = (vd.get("location") or {}).get("latLng") or {}
        lat = ll.get("latitude") or (float(meta["venueLat"]) if meta.get("venueLat") else None)
        lng = ll.get("longitude") or (float(meta["venueLng"]) if meta.get("venueLng") else None)
        tr = show.get("timeRange") or {}
        start = from_epoch(show.get("show_time_unix")) or from_iso_utc(tr.get("startTime"))
        if req and (start is None or start.date() != req.date
                    or not (req.time_window.start <= start.time() <= req.time_window.end)):
            rejected.append(f"show {p.show_id} is not on {req.date} inside the time window")
            continue
        out.append(EventOption(
            id=p.event_id, show_id=p.show_id, ticket_id=p.ticket_id,
            title=meta.get("eventName") or show.get("name") or p.event_id,
            ticket_name=ticket.get("name") or "",
            venue=vd.get("name") or meta.get("venueName") or "",
            venue_id=venue_id, area=meta.get("area") or (meta.get("location") or "").split(",")[0].strip() or None, lat=lat, lng=lng,
            start=start,
            end=from_iso_utc(tr.get("endTime")),
            price_per_person=inr(price.get("discountedPrice") or price.get("price")) or 0,
            available_inventory=ticket.get("availableInventory"),
            sources=[rec.call_id] + ([meta_rec.call_id] if meta_rec else []),
        ))
    return out, rejected


# ----------------------------------------------------------------------------- dineout


def _deals(raw: list[dict]) -> list[DealOption]:
    return [DealOption(item_id=str(d.get("itemId")), title=d.get("title") or "", is_free=bool(d.get("isFree")),
                       booking_price=inr(d.get("bookingPrice")) or 0, discount_pct=int(d.get("discountPercentage") or 0))
            for d in raw if not d.get("soldOut")]


def hydrate_tables(sel: TableSelection, ev: Evidence, req: NightRequest) -> tuple[list[TableOption], list[str]]:
    out, rejected = [], []
    for p in sel.picks:
        srcs, row, details = ev.dineout_restaurant(p.restaurant_id)
        if not row:
            rejected.append(f"restaurant {p.restaurant_id}")
            continue
        slot_rec, raw_slots = ev.dineout_slots(p.restaurant_id)
        slots = []
        for s in raw_slots:
            t = from_epoch(s.get("reservationTime"))
            if not t or t.date() != req.date or not (req.time_window.start <= t.time() <= req.time_window.end):
                continue
            if s.get("availableInventory") == 0:
                continue
            slots.append(TableSlot(time=t, slot_id=int(s.get("slotId") or 0), available=s.get("availableInventory"),
                                   deals=_deals(s.get("deals") or [])))   # a deal is preferred, not required
        lat, lng = map_destination((details or {}).get("locationMapUrl"))
        dist = km(row.get("distance"))
        if dist is None and lat is not None:
            dist = round(haversine_km((req.area_lat, req.area_lng), (lat, lng)), 2)
        rating = row.get("avgRating") or (row.get("rating") or {}).get("value")
        out.append(TableOption(
            restaurant_id=p.restaurant_id, name=row.get("name") or "", lat=lat, lng=lng,
            distance_km_from_area=dist, cost_for_two=inr(row.get("costForTwo")),
            rating=float(rating) if rating not in (None, "") else None,
            cuisines=row.get("cuisines") or row.get("cuisine") or [], slots=slots,
            sources=srcs + ([slot_rec.call_id] if slot_rec else []),
        ))
    return out, rejected


# ----------------------------------------------------------------------------- food


def hydrate_delivery(sel: DeliverySelection, ev: Evidence, req: NightRequest) -> tuple[list[DeliveryOption], list[str]]:
    out, rejected = [], []
    qty = max(1, req.party_size // 2 + req.party_size % 2)  # one dessert per two people, rounded up
    for p in sel.picks:
        items, srcs, eta, dist, name = [], [], None, None, None
        for dish in p.items:
            rec, it, _ = ev.food_item(dish.menu_item_id)
            if not rec or str(it.get("restaurant_id")) != p.restaurant_id:
                rejected.append(f"menu item {dish.menu_item_id} at {p.restaurant_id}")
                continue
            if not it.get("inStock"):
                rejected.append(f"menu item {dish.menu_item_id} out of stock")
                continue
            items.append(DeliveryItem(menu_item_id=dish.menu_item_id, name=it.get("name") or "",
                                      price=inr(it.get("price")) or 0, quantity=qty, is_veg=it.get("isVeg")))
            srcs.append(rec.call_id)
            eta = eta or it.get("deliveryTimeMinutes")
            dist = dist or it.get("distanceKm")
            name = name or it.get("restaurant_name")
        if not items:
            continue
        rsrcs, rrow = ev.food_restaurant(p.restaurant_id)
        if rrow.get("availabilityStatus") not in (None, "OPEN") or rrow.get("isOpen") is False:
            rejected.append(f"restaurant {p.restaurant_id} closed")
            continue
        out.append(DeliveryOption(
            restaurant_id=p.restaurant_id, restaurant=name or rrow.get("name") or "",
            items=items, est_total=sum(i.price * i.quantity for i in items),
            eta_minutes=eta or rrow.get("deliveryTimeMinutes"), distance_km=dist or rrow.get("distanceKm"),
            sources=sorted(set(srcs + rsrcs)),
        ))
    return out, rejected


# ----------------------------------------------------------------------------- instamart


def _line(ev: Evidence, spin: str | None, qty: int, rejected: list[str], srcs: list[str]) -> BasketLine | None:
    if not spin:
        return None
    rec, v, prod = ev.im_variation(spin)
    if not rec:
        rejected.append(f"spinId {spin}")
        return None
    srcs.append(rec.call_id)
    max_q = v.get("maxQuantity") or qty
    return BasketLine(
        spin_id=spin, sku_id=v.get("skuId"), name=v.get("displayName") or prod.get("displayName") or "",
        brand=v.get("brandName") or prod.get("brand"), pack=v.get("quantityDescription"),
        unit_price=inr((v.get("price") or {}).get("offerPrice") or (v.get("price") or {}).get("mrp")) or 0,
        quantity=max(1, min(qty, int(max_q))), in_stock=bool(v.get("isInStockAndAvailable")),
        image_url=v.get("imageUrl"),
    )


def _category(ev: Evidence, pick: CategoryPick, qty: int, rejected: list[str], srcs: list[str], label: str) -> BasketCategory:
    chosen = _line(ev, pick.chosen_spin_id, qty, rejected, srcs)
    alt = _line(ev, pick.alternate_spin_id, qty, rejected, srcs)
    if chosen and not chosen.in_stock:
        chosen, alt = (alt, None) if alt and alt.in_stock else (None, alt)
    ok = chosen is not None
    return BasketCategory(chosen=chosen, alternate=alt, in_stock=ok, note="" if ok else f"No {label} in stock at your address")


def hydrate_basket(sel: BasketSelection, ev: Evidence, req: NightRequest, cfg: dict) -> tuple[MorningBasket, list[str]]:
    rejected: list[str] = []
    srcs: list[str] = []
    cats = cfg["categories"]
    n = req.party_size
    per = lambda c: max(1, math.ceil(cats[c]["qty_per_person"] * n))  # noqa: E731
    yogurt = _category(ev, sel.yogurt, per("yogurt"), rejected, srcs, "yogurt")
    fruits = [_category(ev, f, per("fruits"), rejected, srcs, "fruit") for f in sel.fruits]
    choc = _category(ev, sel.dark_chocolate, per("dark_chocolate"), rejected, srcs, "dark chocolate")

    def total() -> int:
        return sum(c.chosen.unit_price * c.chosen.quantity for c in [yogurt, choc, *fruits] if c.chosen)

    min_order = int(cfg.get("min_order_inr", 99))
    note = ""
    stocked_fruit = [f for f in fruits if f.chosen]
    added: list[str] = []
    while total() < min_order and stocked_fruit:   # top up with fruit, never something unrelated
        f = min(stocked_fruit, key=lambda c: c.chosen.unit_price)
        line = f.chosen
        _, v, _ = ev.im_variation(line.spin_id)
        if line.quantity >= int(v.get("maxQuantity") or 99):
            stocked_fruit.remove(f)
            continue
        line.quantity += 1
        added.append(line.name)
    if added:
        counts = {a: added.count(a) for a in added}
        note = "Added to reach the ₹%d minimum: %s" % (min_order, ", ".join(f"+{c} × {a}" for a, c in counts.items()))
    w = cfg.get("delivery_window", {})
    window = TimeWindow(start=dt.time.fromisoformat(w.get("start", "08:00")), end=dt.time.fromisoformat(w.get("end", "09:00")))
    t = total()
    return MorningBasket(
        yogurt=yogurt, fruits=fruits, dark_chocolate=choc, total=t, min_order=min_order,
        meets_min_order=t >= min_order, top_up_note=note, delivery_window=window,
        sources=sorted(set(srcs)),
    ), rejected
