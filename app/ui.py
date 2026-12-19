"""Recipe Cart page. `render_page(run)` takes the function that builds a cart, so tests can
drive it with recorded Instamart data and the app with live Swiggy."""
from __future__ import annotations

from html import escape
from pathlib import Path
from typing import Callable

import streamlit as st

from recipe_cart.cart import _fmt

EXAMPLES = ["Paneer butter masala for 4, under ₹600", "Dal tadka for 2", "Egg fried rice for 2"]
_CSS = (Path(__file__).parent / "style.css").read_text()
_SOURCE = {"groq": "Ingredients suggested by Groq", "recipe_book": "From the recipe book",
           "typed": "Your list"}
_ICONS = [("paneer", "🧀"), ("cheese", "🧀"), ("egg", "🥚"), ("milk", "🥛"), ("curd", "🥛"),
          ("yogurt", "🥛"), ("cream", "🥛"), ("butter", "🧈"), ("ghee", "🧈"), ("tomato", "🍅"),
          ("onion", "🧅"), ("garlic", "🧄"), ("ginger", "🫚"), ("chicken", "🍗"), ("rice", "🍚"),
          ("dal", "🫘"), ("rajma", "🫘"), ("chana", "🫘"), ("banana", "🍌"), ("apple", "🍎"),
          ("potato", "🥔"), ("carrot", "🥕"), ("chilli", "🌶️"), ("capsicum", "🫑"), ("bread", "🍞"),
          ("pav", "🍞"), ("atta", "🌾"), ("lemon", "🍋"), ("spinach", "🥬"), ("coriander", "🌿"),
          ("mint", "🌿"), ("peas", "🫛"), ("pasta", "🍝"), ("cashew", "🥜"), ("peanut", "🥜")]


def _icon(name: str) -> str:
    return next((i for k, i in _ICONS if k in name), "🛒")


def _hero(demo: bool) -> None:
    st.markdown(
        '<div class="rc-hero"><div class="rc-emblem" aria-hidden="true">🥘</div><h1>Recipe Cart</h1>'
        "<p>Tell it what you're cooking; get a priced Instamart cart. Nothing is ordered without you.</p>"
        '<div class="rc-steps"><span>1 · dish</span><span>2 · ingredients</span>'
        "<span>3 · Instamart prices</span><span>4 · your cart</span></div></div>",
        unsafe_allow_html=True)
    if demo:
        st.markdown('<div class="rc-demo">Demo data: recorded Instamart results for banana, apple, '
                    "yogurt and dark chocolate. Other items show as not found.</div>", unsafe_allow_html=True)


def _pick_example(text: str) -> None:
    st.session_state.dish = text
    st.session_state.own_list = False
    st.session_state.run_now = True


def _tiles(p) -> str:
    items = sum(1 for _ in p.lines)
    if p.budget is None:
        third = '<div class="rc-tile"><div class="k">Budget</div><div class="v">—</div></div>'
    else:
        left = p.budget - p.total
        cls, label = ("ok", f"₹{_fmt(left)}") if left >= 0 else ("over", f"₹{_fmt(-left)}")
        third = (f'<div class="rc-tile"><div class="k">{"Left" if left >= 0 else "Over"} of ₹{_fmt(p.budget)}'
                 f'</div><div class="v {cls}">{label}</div></div>')
    tiles = (f'<div class="rc-tiles"><div class="rc-tile"><div class="k">Cart total</div>'
             f'<div class="v">₹{_fmt(p.total)}</div></div>'
             f'<div class="rc-tile"><div class="k">Products</div><div class="v">{items}</div></div>{third}</div>')
    if p.budget:
        pct = min(100, round(100 * p.total / p.budget))
        tiles += (f'<div class="rc-bar{" over" if p.total > p.budget else ""}">'
                  f'<div style="width:{pct}%"></div></div>')
    return tiles


def _line(l) -> str:
    badges = ('<span class="rc-badge usual">⭐ your usual</span>' if l.product.go_to else "") + \
        "".join(f'<span class="rc-badge info">↓ {escape(f)}</span>' if f.startswith("switched")
                else f'<span class="rc-badge flag">⚠ {escape(f)}</span>' for f in l.flags)
    each = f"<small>₹{_fmt(l.product.price)} each</small>" if l.packs > 1 else ""
    return (f'<div class="rc-line"><div class="rc-icon" aria-hidden="true">{_icon(l.ingredient.name)}</div>'
            f'<div><div class="rc-ing">{escape(l.ingredient.name)}</div>'
            f'<div class="rc-prod">{escape(l.product.name)}</div>'
            f'<div class="rc-pack">{escape(l.product.pack_text)} × {l.packs}</div>{badges}</div>'
            f'<div class="rc-price">₹{_fmt(l.line_total)}{each}</div></div>')


def _chips(label: str, items, cls: str = "") -> str:
    if not items:
        return ""
    chips = "".join(f'<span class="rc-chip {cls}">{escape(i.name)}</span>' for i in items)
    return f'<div class="rc-group"><div class="rc-label">{label}</div>{chips}</div>'


def _cart(r) -> None:
    p = r.proposal
    st.markdown(
        f'<div class="rc-dish"><h2>{escape(r.request.dish.capitalize())}</h2>'
        f'<span class="rc-pill">serves {r.request.servings} · {_SOURCE[r.request.source]}</span></div>'
        '<div class="rc-sub">Quantities are suggestions; pack sizes and prices are Instamart\'s.</div>'
        + _tiles(p), unsafe_allow_html=True)
    for f in p.flags:
        st.warning(f)
    body = "".join(_line(l) for l in p.lines) or '<div class="rc-empty">No products found.</div>'
    body += _chips("Not found on Instamart", p.missing, "missing")
    body += _chips("Dropped to fit the budget", p.dropped_optional)
    body += _chips("Skipped · you probably have these", p.skipped_pantry)
    st.markdown(body, unsafe_allow_html=True)


def render_page(run: Callable, demo: bool = False) -> None:
    st.set_page_config(page_title="Recipe Cart", page_icon="🛒", layout="centered")
    st.markdown(f"<style>{_CSS}</style>", unsafe_allow_html=True)
    _hero(demo)

    st.markdown('<div class="rc-label">What are you cooking?</div>', unsafe_allow_html=True)
    text = st.text_input("What are you cooking?", key="dish", placeholder=EXAMPLES[0],
                         label_visibility="collapsed")
    cols = st.columns(len(EXAMPLES))
    for i, (col, ex) in enumerate(zip(cols, EXAMPLES)):
        col.button(ex.split(",")[0], key=f"ex{i}", on_click=_pick_example, args=(ex,),
                   use_container_width=True)

    own = st.toggle("I'll type the ingredients", key="own_list")
    typed = st.text_area("One per line: “paneer 400 g”, “eggs 6”", key="items") if own else None
    pantry = st.checkbox("Also buy salt, oil and spices", key="pantry")

    clicked = st.button("Build my cart", key="go", type="primary")
    if not (clicked or st.session_state.pop("run_now", False)):
        st.markdown('<div class="rc-foot">Read-only: Recipe Cart searches Instamart and never adds '
                    "to your cart or places an order. Powered by Instamart.</div>", unsafe_allow_html=True)
        return
    if not (text or "").strip() and not typed:
        st.info("Type a dish, or tap one of the examples.")
        return
    with st.spinner("Searching Instamart…"):
        r = run(text or "your list", typed or None, pantry)
    if r.proposal:
        _cart(r)
    if r.address_needs_confirmation:
        st.warning("Using Swiggy's first-ranked saved address; check it in the app before ordering.")
    for n in r.notes:
        st.warning(n)
    st.markdown(f'<div class="rc-foot">{r.calls} Swiggy calls · {r.seconds:.1f}s · Nothing is added '
                "to your Swiggy cart; open Instamart to order. Powered by Instamart.</div>",
                unsafe_allow_html=True)
