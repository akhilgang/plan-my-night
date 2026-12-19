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

from app.ui import render_page  # noqa: E402
from recipe_cart.llm import optional_groq  # noqa: E402
from recipe_cart.pipeline import CartResult, plan_cart  # noqa: E402
from recipe_cart.swiggy.caller import is_rate_limit  # noqa: E402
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


render_page(lambda text, typed, pantry: asyncio.run(_live(text, typed, pantry)), demo=DEMO)
