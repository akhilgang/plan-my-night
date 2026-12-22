"""uv run streamlit run app/streamlit_app.py"""
import asyncio
import os
import sys
import urllib.parse
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import yaml  # noqa: E402
import streamlit as st  # noqa: E402
from dotenv import load_dotenv  # noqa: E402

load_dotenv()

from app.ui import CartActions, render_page  # noqa: E402
from recipe_cart.llm import optional_groq  # noqa: E402
from recipe_cart.pipeline import CartResult, plan_cart  # noqa: E402
from recipe_cart.swiggy.caller import is_rate_limit  # noqa: E402
from recipe_cart.swiggy.cart_writer import ApplyResult, apply_add, preview_add  # noqa: E402
from recipe_cart.swiggy.client import SwiggyMCP  # noqa: E402
from recipe_cart.swiggy.replay import ReplayInstamart  # noqa: E402
from recipe_cart.swiggy.auth import (  # noqa: E402
    AuthError, SessionTokenStore, finish_session_authorization, start_session_authorization,
)

try:
    _cloud_secrets = st.secrets
except Exception:
    _cloud_secrets = {}
if _cloud_secrets.get("GROQ_API_KEY"):
    os.environ.setdefault("GROQ_API_KEY", _cloud_secrets["GROQ_API_KEY"])
DEMO = os.environ.get("RECIPE_CART_REPLAY", _cloud_secrets.get("RECIPE_CART_REPLAY", "0")) == "1"
SETTINGS = yaml.safe_load((ROOT / "config" / "settings.yaml").read_text())
TOKEN_STORE = SessionTokenStore(st.session_state)


def _hosted_login() -> None:
    # Streamlit Cloud redirects back to the app root with ?code=...&state=...
    code, state = st.query_params.get("code"), st.query_params.get("state")
    if code or state or st.query_params.get("error"):
        try:
            finish_session_authorization("?" + urllib.parse.urlencode(st.query_params.to_dict()),
                                         st.session_state.pop("swiggy_pending", None), TOKEN_STORE)
            st.session_state["swiggy_login_notice"] = "Connected to Swiggy for this browser session."
        except AuthError as e:
            st.session_state["swiggy_login_notice"] = str(e)
        finally:
            st.query_params.clear()
        st.rerun()

    st.sidebar.subheader("Swiggy connection")
    if DEMO:
        st.sidebar.caption("Demo mode uses recorded product data.")
        return
    if TOKEN_STORE.load():
        st.sidebar.success("Connected for this browser session")
        if st.sidebar.button("Disconnect Swiggy"):
            TOKEN_STORE.clear()
            st.rerun()
    else:
        if notice := st.session_state.pop("swiggy_login_notice", None):
            st.sidebar.warning(notice)
        redirect = st.secrets.get("SWIGGY_OAUTH_REDIRECT",
                                  os.environ.get("SWIGGY_OAUTH_REDIRECT", "https://recipe-to-cart.streamlit.app/"))
        if st.sidebar.button("Log in with Swiggy"):
            try:
                url, pending = start_session_authorization(redirect)
                st.session_state["swiggy_pending"] = pending
                st.session_state["swiggy_login_url"] = url
            except Exception as e:  # keep provider details out of logs/UI
                st.sidebar.error(f"Could not start Swiggy login ({type(e).__name__}).")
        if url := st.session_state.get("swiggy_login_url"):
            st.sidebar.link_button("Continue to Swiggy", url)


async def _live(text, typed, include_pantry):
    groq = optional_groq()
    try:
        async with (ReplayInstamart() if DEMO else SwiggyMCP(servers=("instamart",), token_store=TOKEN_STORE)) as mcp:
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
    return ReplayInstamart() if DEMO else SwiggyMCP(servers=("instamart",), token_store=TOKEN_STORE)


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


st.set_page_config(page_title="Recipe Cart", page_icon="🛒", layout="centered")
_hosted_login()
render_page(lambda text, typed, pantry: asyncio.run(_live(text, typed, pantry)), demo=DEMO,
            cart=CartActions(preview=lambda lines: asyncio.run(_preview(lines)),
                             apply=lambda plan: asyncio.run(_apply(plan))))
