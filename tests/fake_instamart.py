"""A stand-in for SwiggyMCP that serves recorded Instamart fixtures."""
import json
from pathlib import Path

import httpx

FIX = Path(__file__).parent / "fixtures"
ADDRESS = "addr-test-1"


def _fixture(query: str) -> dict:
    f = FIX / f"im_search_{query.replace(' ', '_')}.json"
    return json.loads(f.read_text()) if f.exists() else {"products": []}


class FakeInstamart:
    def __init__(self, rate_limit_after: int | None = None, fail: set[str] = frozenset(),
                 addresses: dict | None = None, cart: list[dict] | None = None, cap: dict | None = None):
        self.calls: list[tuple[str, str, dict]] = []
        self.rate_limit_after = rate_limit_after
        self.fail = fail
        self.addresses = addresses or {"addresses": [{"id": ADDRESS}],
                                       "resolution": {"defaultAddressId": ADDRESS}}
        # Synthetic cart (shape is a guess at Swiggy's: items with spinId/skuId/quantity).
        self.cart = cart if cart is not None else []
        self.cap = cap or {}            # spinId -> most Swiggy will accept, to test verification
        self.writes: list[dict] = []

    async def call(self, server, name, args=None, **kw):
        args = dict(args or {})
        self.calls.append((server, name, args))
        if self.rate_limit_after is not None and len(self.calls) > self.rate_limit_after:
            req = httpx.Request("POST", "https://mcp.swiggy.com/im")
            raise httpx.HTTPStatusError("429 Too Many Requests", request=req,
                                        response=httpx.Response(429, request=req))
        if name in self.fail or args.get("query") in self.fail:
            raise RuntimeError(f"{name} broke")
        if name == "get_addresses":
            return self.addresses
        if name == "your_go_to_items":
            return json.loads((FIX / "im_goto_synthetic.json").read_text())
        if name == "search_products":
            return _fixture(args["query"])
        if name == "get_cart":
            return {"cart": {"items": [dict(i) for i in self.cart], "billTotal": 0}}
        if name == "update_cart":
            assert kw.get("allow_write") is True, "update_cart must be an explicit write"
            self.writes.append(args)
            self.cart = [{"spinId": i["spinId"], "skuId": i.get("skuId"), "displayName": f"item {i['spinId']}",
                          "quantity": min(i["quantity"], self.cap.get(i["spinId"], i["quantity"]))}
                         for i in args["items"]]
            return {"success": True}
        raise AssertionError(f"unexpected tool {name}")
