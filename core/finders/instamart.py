"""Instamart: next-morning basket — yogurt, fruits, dark chocolate — go-to brands first, in stock only."""

from __future__ import annotations

import re
from typing import Iterator

from core.finders.base import Caller
from core.schemas import BasketSelection, CategoryPick, NightRequest

_PCT = re.compile(r"(\d{2,3})\s*%")
_FLAVOURED = re.compile(r"blueberry|strawberry|mango|vanilla|honey|flavou?red|amrakhand|shrikhand|lassi|drink", re.I)


def cocoa_pct(name: str) -> int | None:
    m = _PCT.search(name or "")
    return int(m.group(1)) if m else None


def _variations(data: dict | None) -> Iterator[tuple[dict, dict]]:
    d = data or {}
    for p in (d.get("products") or []) + (d.get("similarProducts") or []):
        for v in p.get("variations") or []:
            yield v, p


def _price(v: dict) -> float:
    p = v.get("price") or {}
    return float(p.get("offerPrice") or p.get("mrp") or 1e9)


def _name(v: dict, p: dict) -> str:
    return (v.get("displayName") or p.get("displayName") or "").lower()


def _pick(cands: list[tuple[dict, dict]], goto: set[str], key) -> CategoryPick:
    seen, uniq = set(), []
    for v, p in cands:
        if v.get("isInStockAndAvailable") and v.get("spinId") and v["spinId"] not in seen:
            seen.add(v["spinId"])
            uniq.append((v, p))
    uniq.sort(key=lambda vp: (key(vp), vp[0]["spinId"] not in goto, _price(vp[0])))
    ids = [v["spinId"] for v, _ in uniq]
    return CategoryPick(chosen_spin_id=ids[0] if ids else None, alternate_spin_id=ids[1] if len(ids) > 1 else None)


async def find_basket(req: NightRequest, caller: Caller, cfg: dict) -> BasketSelection:
    cats = cfg["categories"]
    goto_data = await caller.call("your_go_to_items", {})
    goto_vars = list(_variations(goto_data))
    goto = {v.get("spinId") for v, _ in goto_vars}

    async def gather(queries: list[str], match) -> list[tuple[dict, dict]]:
        found = [vp for vp in goto_vars if match(_name(*vp))]
        for q in queries:
            found += [vp for vp in _variations(await caller.call("search_products", {"query": q})) if match(_name(*vp))]
            if any(v.get("isInStockAndAvailable") for v, _ in found):
                break
        return found

    # yogurt: plain/Greek, not flavoured; the configured type first
    ytype = cats["yogurt"].get("type", "greek")
    is_yogurt = lambda n: ("yogurt" in n or "curd" in n) and not _FLAVOURED.search(n)  # noqa: E731
    yogurt = _pick(await gather(cats["yogurt"]["queries"], is_yogurt), goto,
                   lambda vp: ytype not in _name(*vp))

    # fruits: one per query word until `pick` distinct fruits are found
    fruits: list[CategoryPick] = []
    for q in cats["fruits"]["queries"]:
        if len(fruits) >= int(cats["fruits"].get("pick", 2)):
            break
        word = q.split()[0].lower().rstrip("s")
        cp = _pick(await gather([q], lambda n, w=word: w in n and not _FLAVOURED.search(n)), goto, lambda vp: 0)
        if cp.chosen_spin_id:
            fruits.append(cp)

    # dark chocolate: >= min cocoa first, then unknown %, then lower; cheapest within a group
    min_pct = int(cats["dark_chocolate"].get("min_cocoa_pct", 70))
    is_dark = lambda n: "dark" in n and ("chocolate" in n or "cocoa" in n)  # noqa: E731

    def cocoa_rank(vp):
        pct = cocoa_pct(_name(*vp))
        return 0 if pct is not None and pct >= min_pct else (1 if pct is None else 2)
    choc = _pick(await gather(cats["dark_chocolate"]["queries"], is_dark), goto, cocoa_rank)
    return BasketSelection(yogurt=yogurt, fruits=fruits, dark_chocolate=choc)
