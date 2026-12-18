"""Food: search dessert items, group by restaurant (one cart = one restaurant), pick cheap, quick, in stock."""

from __future__ import annotations

import asyncio
from collections import defaultdict

from core.finders.base import Caller, keyword_score
from core.schemas import DeliveryPick, DeliverySelection, DishPick, NightRequest

MAX_QUERIES = 2
MAX_PICKS = 3
ITEMS_PER_RESTAURANT = 2


def _price(it: dict) -> float:
    try:
        return float(it.get("price"))
    except (TypeError, ValueError):
        return 1e9


async def find_delivery(req: NightRequest, caller: Caller, cfg: dict) -> DeliverySelection:
    wants = req.dessert_prefs[:MAX_QUERIES] or ["dessert"]
    results = await asyncio.gather(*(caller.call("search_menu", {"query": q}) for q in wants))
    by_rest: dict[str, dict[str, dict]] = defaultdict(dict)
    for data in results:
        for it in (data or {}).get("items") or []:
            if it.get("inStock") and it.get("menu_item_id") and it.get("restaurant_id"):
                by_rest[str(it["restaurant_id"])].setdefault(str(it["menu_item_id"]), it)

    def score(items: list[dict]):
        best = max(keyword_score(i.get("name", ""), wants) for i in items)
        eta = min(i.get("deliveryTimeMinutes") or 99 for i in items)
        return (-best, eta, min(_price(i) for i in items))

    ranked = sorted(by_rest.items(), key=lambda kv: score(list(kv[1].values())))
    picks = []
    for rid, items in ranked[:MAX_PICKS]:
        chosen = sorted(items.values(), key=lambda i: (-keyword_score(i.get("name", ""), wants), _price(i)))
        picks.append(DeliveryPick(restaurant_id=rid,
                                  items=[DishPick(menu_item_id=str(i["menu_item_id"])) for i in chosen[:ITEMS_PER_RESTAURANT]]))
    return DeliverySelection(picks=picks)
