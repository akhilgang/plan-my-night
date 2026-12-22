"""One Instamart search per ingredient (at most N in flight), plus the user's usual items."""
from __future__ import annotations

import asyncio

from recipe_cart.schemas import Ingredient
from recipe_cart.swiggy.caller import InstamartCaller


async def search_all(caller: InstamartCaller, items: list[Ingredient],
                     max_in_flight: int = 4) -> dict[str, dict | None]:
    gate = asyncio.Semaphore(max_in_flight)
    queries = list(dict.fromkeys(i.search for i in items))

    async def one(q: str):
        async with gate:
            return q, await caller.call("search_products", {"query": q})

    return dict(await asyncio.gather(*(one(q) for q in queries)))


async def go_to_spins(caller: InstamartCaller) -> frozenset[str]:
    """spinIds of the user's usual items. Used only to rank; never stored."""
    data = await caller.call("your_go_to_items", {}) or {}
    return frozenset(v["spinId"] for p in data.get("products") or []
                     for v in p.get("variations") or [] if v.get("spinId"))
