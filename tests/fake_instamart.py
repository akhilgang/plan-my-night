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
                 addresses: dict | None = None):
        self.calls: list[tuple[str, str, dict]] = []
        self.rate_limit_after = rate_limit_after
        self.fail = fail
        self.addresses = addresses or {"addresses": [{"id": ADDRESS}],
                                       "resolution": {"defaultAddressId": ADDRESS}}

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
        raise AssertionError(f"unexpected tool {name}")
