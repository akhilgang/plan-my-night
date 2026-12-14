"""Read/write split of every Swiggy MCP tool, per server.

Built from the docs reference (Food 20, Instamart 16, Dineout 11, Scenes 15 = 62) plus
`add_gift_pack_to_cart`, which is live but not in the docs index (63), and checked against the live `tools/list` by scripts/list_tools.py. A live tool that is not
in this table is treated as WRITE (blocked) until someone classifies it here.

access:
  read  - no side effects
  write - creates/changes carts, orders, bookings, addresses or payments

role (who may hold the tool):
  specialist - discovery reads handed to the planning specialists
  gate       - only the Action gate (all writes, plus cart/payment-stage reads)
  post_order - tracking / order history; not used for planning (personal data)
  none       - never handed to an LLM (support / widget-render tools)
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

Server = Literal["food", "instamart", "dineout", "scenes"]
Access = Literal["read", "write"]
Role = Literal["specialist", "gate", "post_order", "none"]

SERVERS: tuple[Server, ...] = ("food", "instamart", "dineout", "scenes")


@dataclass(frozen=True)
class ToolSpec:
    server: Server
    name: str
    stage: str
    access: Access
    role: Role


def _t(server: Server, stage: str, name: str, access: Access, role: Role) -> ToolSpec:
    return ToolSpec(server, name, stage, access, role)


REGISTRY: tuple[ToolSpec, ...] = (
    # ---------------- Food (/food) — 20
    _t("food", "discover", "get_addresses", "read", "specialist"),
    _t("food", "discover", "search_restaurants", "read", "specialist"),
    _t("food", "discover", "search_menu", "read", "specialist"),
    _t("food", "discover", "get_restaurant_menu", "read", "specialist"),
    _t("food", "discover", "create_address", "write", "gate"),
    _t("food", "discover", "delete_address", "write", "gate"),
    _t("food", "cart", "fetch_food_coupons", "read", "gate"),
    _t("food", "cart", "get_food_cart", "read", "gate"),
    _t("food", "cart", "update_food_cart", "write", "gate"),
    _t("food", "cart", "apply_food_coupon", "write", "gate"),
    _t("food", "cart", "flush_food_cart", "write", "gate"),
    _t("food", "payment", "get_payment_options", "read", "gate"),
    _t("food", "payment", "check_payment_status", "write", "gate"),
    _t("food", "payment", "confirm_order", "write", "gate"),
    _t("food", "order", "place_food_order", "write", "gate"),
    _t("food", "track", "get_food_delivery_status", "read", "post_order"),
    _t("food", "track", "get_food_order_details", "read", "post_order"),
    _t("food", "track", "get_food_orders", "read", "post_order"),
    _t("food", "track", "track_food_order", "read", "post_order"),
    _t("food", "support", "report_error", "write", "none"),
    # ---------------- Instamart (/im) — 17 live
    _t("instamart", "discover", "get_addresses", "read", "specialist"),
    _t("instamart", "discover", "search_products", "read", "specialist"),
    _t("instamart", "discover", "your_go_to_items", "read", "specialist"),
    _t("instamart", "discover", "create_address", "write", "gate"),
    _t("instamart", "discover", "delete_address", "write", "gate"),
    _t("instamart", "cart", "get_cart", "read", "gate"),
    _t("instamart", "cart", "update_cart", "write", "gate"),
    _t("instamart", "cart", "clear_cart", "write", "gate"),
    _t("instamart", "cart", "add_gift_pack_to_cart", "write", "gate"),  # live-only (gift packs, Nov 2026)
    _t("instamart", "payment", "get_payment_options", "read", "gate"),
    _t("instamart", "payment", "check_payment_status", "write", "gate"),
    _t("instamart", "payment", "confirm_order", "write", "gate"),
    _t("instamart", "order", "checkout", "write", "gate"),
    _t("instamart", "track", "get_delivery_status", "read", "post_order"),
    _t("instamart", "track", "get_orders", "read", "post_order"),
    _t("instamart", "track", "track_order", "read", "post_order"),
    _t("instamart", "support", "report_error", "write", "none"),
    # ---------------- Dineout (/dineout) — 11
    _t("dineout", "find", "search_restaurants_dineout", "read", "specialist"),
    _t("dineout", "find", "get_restaurant_details", "read", "specialist"),
    _t("dineout", "reserve", "get_available_slots", "read", "specialist"),
    _t("dineout", "find", "render_restaurants_dineout", "read", "none"),  # widget renderer
    _t("dineout", "reserve", "create_cart", "write", "gate"),
    _t("dineout", "reserve", "book_table", "write", "gate"),
    _t("dineout", "payment", "get_payment_options", "read", "gate"),
    _t("dineout", "payment", "check_payment_status", "write", "gate"),
    _t("dineout", "payment", "confirm_order", "write", "gate"),
    _t("dineout", "manage", "get_booking_status", "read", "post_order"),
    _t("dineout", "support", "report_error", "write", "none"),
    # ---------------- Scenes (/scenes) — 15
    _t("scenes", "discover", "discover_events", "read", "specialist"),
    _t("scenes", "discover", "search_events", "read", "specialist"),
    _t("scenes", "discover", "get_events_collection", "read", "specialist"),
    _t("scenes", "discover", "get_event_details", "read", "specialist"),
    _t("scenes", "discover", "get_event_venue_info", "read", "specialist"),
    _t("scenes", "discover", "get_saved_locations", "read", "specialist"),
    _t("scenes", "tickets", "list_event_shows", "read", "specialist"),
    _t("scenes", "tickets", "create_event_cart", "write", "gate"),
    _t("scenes", "tickets", "get_event_cart", "read", "gate"),
    _t("scenes", "payment", "get_payment_options", "read", "gate"),
    _t("scenes", "payment", "check_payment_status", "write", "gate"),
    _t("scenes", "payment", "confirm_order", "write", "gate"),
    _t("scenes", "booking", "place_event_order", "write", "gate"),
    _t("scenes", "booking", "get_event_booking_status", "read", "post_order"),
    _t("scenes", "support", "report_error", "write", "none"),
)

# Order placement: the server does NOT de-duplicate these (docs/reference/errors) — never auto-retry.
NON_IDEMPOTENT = frozenset({"place_food_order", "checkout", "book_table", "place_event_order", "confirm_order"})

_INDEX = {(t.server, t.name): t for t in REGISTRY}


def get(server: Server, name: str) -> ToolSpec | None:
    return _INDEX.get((server, name))


def tools_for(server: Server, role: Role | None = None, access: Access | None = None) -> list[ToolSpec]:
    return [t for t in REGISTRY if t.server == server and (role is None or t.role == role)
            and (access is None or t.access == access)]


def specialist_tool_names(server: Server) -> frozenset[str]:
    return frozenset(t.name for t in tools_for(server, role="specialist"))


def is_write(server: Server, name: str) -> bool:
    """Unknown tools are treated as writes: fail closed."""
    spec = get(server, name)
    return spec is None or spec.access == "write"


def counts() -> dict[str, int]:
    return {s: len(tools_for(s)) for s in SERVERS}
