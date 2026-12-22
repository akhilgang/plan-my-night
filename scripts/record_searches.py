"""Record live Instamart searches as trimmed test fixtures (tests/fixtures/im_search_<query>.json).

    uv run python scripts/record_searches.py onion tomato "green chilli"

Keeps only product fields Recipe Cart reads. Never writes get_addresses or your_go_to_items.
One search per query; stops at the first rate limit.
"""
from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv  # noqa: E402

load_dotenv()

from recipe_cart.swiggy.caller import InstamartCaller  # noqa: E402
from recipe_cart.swiggy.client import SwiggyMCP  # noqa: E402
from recipe_cart.swiggy.session import resolve_address  # noqa: E402

OUT = ROOT / "tests" / "fixtures"
P_KEYS = ("displayName", "brand", "inStock", "isAvail", "productId")
V_KEYS = ("spinId", "skuId", "quantityDescription", "displayName", "brandName", "price",
          "isInStockAndAvailable", "variantInStock", "rating", "maxQuantity", "imageUrl")


def trim(data: dict, query: str) -> dict:
    def product(p):
        out = {k: p[k] for k in P_KEYS if k in p}
        out["variations"] = [{k: v[k] for k in V_KEYS if k in v} for v in p.get("variations") or []]
        return out
    return {"query": query,
            "products": [product(p) for p in data.get("products") or []],
            "similarProducts": [product(p) for p in data.get("similarProducts") or []]}


async def main(queries: list[str]) -> int:
    async with SwiggyMCP(servers=("instamart",)) as mcp:
        caller = InstamartCaller(mcp)
        if not (await resolve_address(caller)).address_id:
            print("no address:", caller.notes)
            return 1
        for q in queries:
            data = await caller.call("search_products", {"query": q})
            if data is None:
                print("stopped:", caller.notes[-1] if caller.notes else "no data")
                return 2
            path = OUT / f"im_search_{q.replace(' ', '_')}.json"
            path.write_text(json.dumps(trim(data, q), indent=1, ensure_ascii=False) + "\n")
            print("wrote", path.name, len(data.get("products") or []), "products")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main(sys.argv[1:])))
