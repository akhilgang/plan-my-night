"""uv run streamlit run app/streamlit_app.py"""
import asyncio
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import yaml  # noqa: E402
from dotenv import load_dotenv  # noqa: E402

load_dotenv()

from app.ui import CartActions, render_page  # noqa: E402
from recipe_cart.llm import optional_groq  # noqa: E402
from recipe_cart.pipeline import CartResult, plan_cart  # noqa: E402
from recipe_cart.swiggy.caller import is_rate_limit  # noqa: E402
from recipe_cart.swiggy.cart_writer import ApplyResult, apply_add, preview_add  # noqa: E402
from recipe_cart.swiggy.client import SwiggyMCP  # noqa: E402
from recipe_cart.swiggy.replay import ReplayInstamart  # noqa: E402

DEMO = os.environ.get("RECIPE_CART_REPLAY") == "1"  # recorded Instamart data, no login
SETTINGS = yaml.safe_load((ROOT / "config" / "settings.yaml").read_text())


async def _live(text, typed, include_pantry):
    groq = optional_groq()
    try:
        async with (ReplayInstamart() if DEMO else SwiggyMCP(servers=("instamart",))) as mcp:
            return await plan_cart(text, mcp, typed=typed, groq=groq, models=SETTINGS["groq_text_models"],
                                   include_pantry=include_pantry,
                                   max_in_flight=SETTINGS["swiggy"]["max_concurrent_calls"],
                                   max_items=SETTINGS["cart"]["max_ingredients"])
    except BaseException as e:  # noqa: BLE001
        if not is_rate_limit(e):
            raise
        return CartResult(None, None, ["Swiggy rate limit (429) on this account right now; try again later."],
                          rate_limited=True)
    finally:
        if groq:
            await groq.aclose()


RATE_LIMITED = "Swiggy rate limit (429) on this account right now; your cart was not changed. Try again later."


def _session():
    return ReplayInstamart() if DEMO else SwiggyMCP(servers=("instamart",))


async def _preview(lines):
    try:
        async with _session() as mcp:
            return await preview_add(mcp, lines)
    except BaseException as e:  # noqa: BLE001
        if not is_rate_limit(e):
            raise
        return None, [RATE_LIMITED]


async def _apply(plan):
    try:
        async with _session() as mcp:
            return await apply_add(mcp, plan)
    except BaseException as e:  # noqa: BLE001
        if not is_rate_limit(e):
            raise
        return ApplyResult(False, notes=["Swiggy rate limit (429) hit; check your Swiggy app to see what's in "
                                         "your cart before trying again."])


render_page(lambda text, typed, pantry: asyncio.run(_live(text, typed, pantry)), demo=DEMO,
            cart=CartActions(preview=lambda lines: asyncio.run(_preview(lines)),
                             apply=lambda plan: asyncio.run(_apply(plan))))
