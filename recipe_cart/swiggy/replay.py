"""Demo/offline mode: answers Instamart reads from recorded, scrubbed search results.

Used by the app with RECIPE_CART_REPLAY=1 and by the end-to-end UI tests. Only the
queries in tests/fixtures/im_search_*.json have products; anything else returns none.
"""
from __future__ import annotations

import json
from pathlib import Path

from recipe_cart.swiggy import registry as reg
from recipe_cart.swiggy.client import ToolNotAllowed

FIXTURES = Path(__file__).resolve().parents[2] / "tests" / "fixtures"
DEMO_ADDRESS = "demo-address"
_DEMO_CART: list[dict] = []   # a pretend Instamart cart for demo mode; the real one is never touched


class ReplayInstamart:
    def __init__(self, fixtures: Path = FIXTURES):
        self.fixtures = fixtures

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return None

    async def call(self, server: str, name: str, args: dict | None = None, **kw):
        args = args or {}
        if name == "update_cart" and kw.get("allow_write"):
            _DEMO_CART[:] = [{"spinId": i["spinId"], "skuId": i.get("skuId"), "quantity": i["quantity"]}
                             for i in args.get("items", [])]
            return {"success": True}
        if reg.is_write(server, name):
            raise ToolNotAllowed(f"{server}.{name} is a write tool")
        if name == "get_cart":
            return {"cart": {"items": [dict(i) for i in _DEMO_CART]}}
        if name == "get_addresses":
            return {"addresses": [{"id": DEMO_ADDRESS}], "resolution": {"defaultAddressId": DEMO_ADDRESS}}
        if name == "your_go_to_items":
            return self._load("im_goto_synthetic.json") or {"products": []}
        if name == "search_products":
            q = str(args.get("query", "")).strip().lower().replace(" ", "_")
            return self._load(f"im_search_{q}.json") or {"products": []}
        raise ToolNotAllowed(f"{server}.{name} isn't available in replay mode")

    def _load(self, name: str):
        f = self.fixtures / name
        return json.loads(f.read_text()) if f.exists() else None
