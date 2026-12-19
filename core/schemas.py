"""Typed handoffs (Pydantic v2).

Two layers per specialist:
- *Selection* models: what the LLM submits. IDs and choices only, never prices, times or ETAs.
- *Option* models: what the solver consumes. Built by deterministic hydrators that copy every
  number out of a recorded tool result; each option carries `sources` (evidence call ids).
"""

from __future__ import annotations

import datetime as dt
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

IST = dt.timezone(dt.timedelta(hours=5, minutes=30), "IST")


class _M(BaseModel):
    model_config = ConfigDict(extra="forbid")


# --------------------------------------------------------------------------- request


class TimeWindow(_M):
    start: dt.time = dt.time(18, 0)
    end: dt.time = dt.time(23, 59)


class NightRequest(_M):
    """Output of the intent parser (Phase 4). Specialists read it; they never re-parse the prompt."""

    raw_prompt: str = ""
    date: dt.date
    area: str
    area_lat: float
    area_lng: float
    party_size: int = Field(ge=1, le=10)
    budget_inr: int = Field(ge=0)
    time_window: TimeWindow = TimeWindow()
    vibe: list[str] = []           # e.g. ["stand-up comedy"]
    dinner_prefs: list[str] = []   # e.g. ["italian", "rooftop"]
    dessert_prefs: list[str] = []  # e.g. ["gelato"]
    want_event: bool = True
    want_dinner: bool = True
    want_dessert: bool = True


# --------------------------------------------------------------------------- selections (LLM output)


class EventPick(_M):
    event_id: str
    show_id: str
    ticket_id: str
    why: str = Field("", max_length=200)


class EventSelection(_M):
    picks: list[EventPick] = Field(default_factory=list, max_length=5)
    notes: str = ""


class TablePick(_M):
    restaurant_id: str
    why: str = Field("", max_length=200)


class TableSelection(_M):
    picks: list[TablePick] = Field(default_factory=list, max_length=5)
    notes: str = ""


class DishPick(_M):
    menu_item_id: str


class DeliveryPick(_M):
    restaurant_id: str
    items: list[DishPick] = Field(min_length=1, max_length=4)
    why: str = Field("", max_length=200)


class DeliverySelection(_M):
    picks: list[DeliveryPick] = Field(default_factory=list, max_length=4)
    notes: str = ""


class CategoryPick(_M):
    chosen_spin_id: str | None = None      # None => out of stock / nothing suitable
    alternate_spin_id: str | None = None


class BasketSelection(_M):
    yogurt: CategoryPick
    fruits: list[CategoryPick] = Field(default_factory=list, max_length=3)
    dark_chocolate: CategoryPick
    notes: str = ""


# --------------------------------------------------------------------------- options (solver input)


class EventOption(_M):
    id: str                     # event id
    show_id: str
    ticket_id: str
    title: str
    ticket_name: str
    venue: str
    venue_id: str | None = None
    area: str | None = None     # venue locality (Scenes 'area'), used to search Dineout near the venue
    lat: float | None = None
    lng: float | None = None
    start: dt.datetime          # IST-aware
    end: dt.datetime | None = None
    price_per_person: int       # INR, ticket discountedPrice
    available_inventory: int | None = None
    url: str | None = None      # no public URL field in Scenes responses (2026-12)
    sources: list[str]


class DealOption(_M):
    item_id: str
    title: str
    is_free: bool
    booking_price: int          # INR pre-book fee (0 for free reservations)
    discount_pct: int = 0


class TableSlot(_M):
    time: dt.datetime           # IST-aware
    slot_id: int
    available: int | None = None
    deals: list[DealOption]


class TableOption(_M):
    restaurant_id: str
    name: str
    lat: float | None = None
    lng: float | None = None
    distance_km_from_area: float | None = None
    cost_for_two: int | None = None
    rating: float | None = None
    cuisines: list[str] = []
    slots: list[TableSlot]
    sources: list[str]
    search_origin: str | None = None   # "lat,lng" of the venue it was searched around; None = the request area


class DeliveryItem(_M):
    menu_item_id: str
    name: str
    price: int                  # INR per unit
    quantity: int
    is_veg: bool | None = None


class DeliveryOption(_M):
    restaurant_id: str
    restaurant: str
    items: list[DeliveryItem]
    est_total: int              # item subtotal only; fees/taxes are known only once a cart exists
    fees_included: Literal[False] = False
    eta_minutes: int | None = None
    distance_km: float | None = None
    sources: list[str]


class BasketLine(_M):
    spin_id: str
    sku_id: str | None = None
    name: str
    brand: str | None = None
    pack: str | None = None     # quantityDescription, e.g. "85 g x 6"
    unit_price: int             # INR offerPrice
    quantity: int
    in_stock: bool
    image_url: str | None = None


class BasketCategory(_M):
    chosen: BasketLine | None
    alternate: BasketLine | None = None
    in_stock: bool
    note: str = ""


class MorningBasket(_M):
    yogurt: BasketCategory
    fruits: list[BasketCategory]
    dark_chocolate: BasketCategory
    total: int
    min_order: int = 99
    meets_min_order: bool
    top_up_note: str = ""
    delivery_window: TimeWindow
    schedulable: Literal[False] = False   # Instamart checkout has no scheduling parameter (docs, 2026-12)
    sources: list[str]


class SpecialistResult(_M):
    server: Literal["scenes", "dineout", "food", "instamart"]
    options: list[EventOption] | list[TableOption] | list[DeliveryOption] | list[MorningBasket]
    rejected: list[str] = []     # picks that referenced ids never seen in a tool result
    notes: str = ""
    tool_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    latency_ms: float = 0


# --------------------------------------------------------------------------- plans (solver output)


class TimelineItem(_M):
    kind: Literal["event", "dinner", "dessert", "breakfast"]
    start: dt.datetime
    end: dt.datetime | None = None
    title: str
    server: Literal["scenes", "dineout", "food", "instamart"]


class CostLine(_M):
    server: Literal["scenes", "dineout", "food", "instamart"]
    label: str
    amount: int
    estimate: bool = False
    sources: list[str]


class Plan(_M):
    event: EventOption | None = None   # optional: no event fits, or none wanted
    table: TableOption | None = None
    slot: TableSlot | None = None
    dessert: DeliveryOption | None = None
    basket: MorningBasket
    timeline: list[TimelineItem]
    costs: list[CostLine]
    total: int
    budget: int
    slack: int
    party_size: int = 1
    area: str | None = None            # the requested area (dinner distance is from here when there is no event)
    travel_km: float | None = None     # dinner -> venue
    event_km: float | None = None      # requested area -> venue
    vibe_score: float = 0.0
    flags: list[str] = []
    why: str = ""


class NoPlan(_M):
    reason: Literal["no_events", "no_tables", "sold_out", "over_budget", "no_basket"]
    detail: str


class PlanResult(_M):
    plans: list[Plan] = []
    no_plan: NoPlan | None = None
    notes: list[str] = []
