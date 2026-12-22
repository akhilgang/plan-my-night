"""Dish -> priced Instamart cart, from the command line. Read-only.

    uv run python scripts/cart.py "paneer butter masala for 4 under 600"
    uv run python scripts/cart.py "dinner for 2" --items "paneer 400 g, fresh cream 200 ml, eggs 6"
    uv run python scripts/cart.py "dal tadka for 2" --no-groq --include-pantry

Needs a Swiggy login (scripts/auth_login.py). GROQ_API_KEY is optional.
"""
from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import yaml  # noqa: E402
from dotenv import load_dotenv  # noqa: E402

load_dotenv()

from recipe_cart.llm import optional_groq  # noqa: E402
from recipe_cart.pipeline import plan_cart  # noqa: E402
from recipe_cart.render import render_text  # noqa: E402
from recipe_cart.swiggy.caller import is_rate_limit  # noqa: E402
from recipe_cart.swiggy.client import SwiggyMCP  # noqa: E402

SETTINGS = yaml.safe_load((ROOT / "config" / "settings.yaml").read_text())


async def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("request", help='e.g. "paneer butter masala for 4 under 600"')
    ap.add_argument("--items", help="your own ingredient list: 'paneer 400 g, eggs 6'")
    ap.add_argument("--include-pantry", action="store_true", help="also buy salt, oil, spices")
    ap.add_argument("--no-groq", action="store_true", help="recipe book only")
    a = ap.parse_args(argv)

    groq = None if a.no_groq else optional_groq()
    try:
        async with SwiggyMCP(servers=("instamart",)) as mcp:
            r = await plan_cart(a.request, mcp, typed=a.items, groq=groq,
                                models=SETTINGS["groq_text_models"], include_pantry=a.include_pantry,
                                max_in_flight=SETTINGS["swiggy"]["max_concurrent_calls"],
                                max_items=SETTINGS["cart"]["max_ingredients"])
    except BaseException as e:  # noqa: BLE001
        if not is_rate_limit(e):
            raise
        print("Swiggy rate limit (429) on this account right now; try again later.")
        return 2
    finally:
        if groq:
            await groq.aclose()
    print(render_text(r))
    return 0 if r.proposal and r.proposal.lines else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
