"""One-off live check of add-to-cart against the real Instamart cart.

    uv run python scripts/live_cart_check.py            # read only: can we read the cart?
    uv run python scripts/live_cart_check.py --write    # also add ONE pack of a cheap item

Prints counts and the test item only, never what's already in your cart, and saves nothing.
With --write it adds one pack of `--item` (default: green chilli, about ₹9) through the same
review/confirm code the app uses, then checks the cart. Remove it in the Swiggy app afterwards.
Stops at the first 429.
"""
from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv  # noqa: E402

load_dotenv()

from recipe_cart.match import MatchRules, options_from_search, rank  # noqa: E402
from recipe_cart.schemas import CartLine, Ingredient  # noqa: E402
from recipe_cart.swiggy.caller import InstamartCaller, is_rate_limit  # noqa: E402
from recipe_cart.swiggy.cart_writer import CartWriter, plan_add  # noqa: E402


def shape(x, path="", depth=0, out=None) -> list[str]:
    """Key paths and value types only (no values), to confirm where get_cart puts the items."""
    out = [] if out is None else out
    if depth > 5:
        return out
    if isinstance(x, dict):
        for k, v in x.items():
            shape(v, f"{path}.{k}", depth + 1, out)
    elif isinstance(x, list):
        out.append(f"{path}[] ({len(x)})")
        if x:
            shape(x[0], f"{path}[0]", depth + 1, out)
    else:
        out.append(f"{path}: {type(x).__name__}")
    return out


def _items(n: int) -> str:
    return f"{n} item" + ("" if n == 1 else "s")


async def check(mcp, item: str = "green chilli", write: bool = False) -> int:
    w = CartWriter(mcp)
    if not await w.start():
        print("stopped:", "rate limit" if any("rate limit" in n for n in w.notes) else "no address")
        return 2
    if not write:
        try:
            raw = await w._call("get_cart", {})
        except Exception:  # noqa: BLE001
            raw = None
        if raw is not None:
            print("get_cart shape (keys and types only):")
            for line in shape(raw)[:60]:
                print("  ", line)
    current = await w.read()
    if current is None:
        print("stopped: couldn't read the cart (rate limit?)")
        return 2
    print(f"read cart OK: {_items(len(current))}, {sum(i.quantity for i in current)} units")
    if not write:
        return 0
    caller = InstamartCaller(mcp, address_id=w._address)
    data = await caller.call("search_products", {"query": item})
    if data is None:
        print("stopped:", caller.notes[-1] if caller.notes else "search failed")
        return 2
    ing = Ingredient(name=item, qty=1, unit="pcs")
    picks = rank(ing, options_from_search(data), MatchRules.load())
    if not picks:
        print(f"no '{item}' found to test with")
        return 1
    p = min(picks, key=lambda o: o.price)
    plan = plan_add(current, [CartLine(ingredient=ing, product=p, packs=1, line_total=p.price)])
    print(f"adding 1 × {p.name} ({p.pack_text}, ₹{p.price:g})")
    done = await w.apply(plan)
    if done.ok:
        print(f"added and checked: cart now has {_items(len(done.after))}. Remove {p.name} in the Swiggy app.")
        return 0
    print("not confirmed:", "; ".join(done.problems + done.notes))
    return 2 if any("429" in n or "rate limit" in n for n in done.notes) else 1


async def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--write", action="store_true", help="add one pack of --item to the real cart")
    ap.add_argument("--item", default="green chilli")
    a = ap.parse_args()
    from recipe_cart.swiggy.client import SwiggyMCP
    try:
        async with SwiggyMCP(servers=("instamart",)) as mcp:
            return await check(mcp, a.item, a.write)
    except BaseException as e:  # noqa: BLE001
        if not is_rate_limit(e):
            raise
        print("Swiggy rate limit (429) on this account right now; nothing was changed.")
        return 2


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
