"""Recipe Cart page. `render_page(run)` takes the function that builds a cart, so tests can
drive it with recorded Instamart data and the app with live Swiggy."""
from __future__ import annotations

from dataclasses import dataclass
from html import escape
from pathlib import Path
from typing import Callable

import streamlit as st

from app.art import EMBLEM, HERO, STEPS, thumb_url, category, category_color, ingredient_svg, spend_split
from recipe_cart.cart import _fmt

@dataclass
class CartActions:
    """How the page reaches the real (or demo) Instamart cart. preview(lines) -> (plan, notes) reads
    only; apply(plan) -> ApplyResult writes, and is called only from the Confirm button."""
    preview: Callable
    apply: Callable


EXAMPLES = ["Paneer butter masala for 4, under ₹600", "Dal tadka for 2", "Egg fried rice for 2"]
_CSS = (Path(__file__).parent / "style.css").read_text()
_SOURCE = {"groq": "Ingredients suggested by Groq", "recipe_book": "From the recipe book",
           "typed": "Your list"}
_STEP_TEXT = [("Name a dish", "Type what you're cooking, or tap an example. Add “under ₹500” for a budget."),
              ("We list the ingredients", "Groq or the recipe book suggests what to buy; salt and spices you "
               "probably have are left out."),
              ("Instamart prices it", "Real products and pack sizes, counted to cover each item and kept under "
               "your budget.")]


def _hero(demo: bool) -> None:
    st.markdown(
        f'<div class="rc-hero"><div class="rc-emblem">{EMBLEM}</div><div class="rc-hero-art">{HERO}</div>'
        "<h1>Recipe Cart</h1>"
        "<p>Tell it what you're cooking; get a priced Instamart cart. Nothing is ordered without you.</p>"
        "</div>",
        unsafe_allow_html=True)
    if demo:
        st.markdown('<div class="rc-demo">Demo data: recorded Instamart searches for 14 everyday '
                    "items (onion, tomato, eggs, curd, butter, banana…). Other items show as not found.</div>", unsafe_allow_html=True)


def _how_it_works() -> str:
    cards = "".join(f'<div class="rc-step"><div class="rc-step-art">{art}</div><div class="rc-step-n">{i}</div>'
                    f"<h4>{escape(t)}</h4><p>{escape(d)}</p></div>"
                    for i, (art, (t, d)) in enumerate(zip(STEPS, _STEP_TEXT), 1))
    return f'<div class="rc-label rc-how">How it works</div><div class="rc-steps-grid">{cards}</div>'


def _spend(p) -> str:
    """One whole split into categories: a tall segmented bar plus a legend that carries every amount."""
    rows = spend_split([(l.ingredient.name, l.line_total) for l in p.lines])
    if len(rows) < 2:
        return ""
    blocks, legend = "", ""
    for r in rows:
        pct = round(100 * r.share)
        tip = f"{r.name}: ₹{_fmt(r.amount)} ({pct}%)"
        ink = "#FFFFFF" if r.color == "#257de0" else "#191919"
        inside = f"{pct}%" if r.share >= 0.12 else ""
        blocks += (f'<div class="rc-seg-b" style="flex:{r.amount:.2f};background:{r.color};color:{ink}" '
                   f'title="{escape(tip)}">{inside}</div>')
        extra = "" if inside else f" <span>{pct}%</span>"
        legend += (f'<li><i style="background:{r.color}"></i>{escape(r.name)} '
                   f"<b>₹{_fmt(r.amount)}</b>{extra}</li>")
    label = "Where the money goes: " + ", ".join(
        f"{r.name} ₹{_fmt(r.amount)} ({round(100 * r.share)}%)" for r in rows)
    return (f'<div class="rc-spend" role="img" aria-label="{escape(label)}">'
            f'<div class="rc-spend-h">Where the money goes</div><div class="rc-seg">{blocks}</div>'
            f'<ul class="rc-legend">{legend}</ul></div>')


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
    name = l.ingredient.name
    thumb = thumb_url(l.product.image_url)
    # A background layer, not an <img>: if the photo can't load, nothing covers the drawing.
    photo = (f'<span class="rc-photo" role="img" aria-label="{escape(l.product.name)}" '
             f"style=\"background-image:url('{escape(thumb)}')\"></span>" if thumb else "")
    return (f'<div class="rc-line"><div class="rc-icon">{ingredient_svg(name)}{photo}</div>'
            f'<div><div class="rc-ing"><i style="background:{category_color(name)}" title="{escape(category(name))}">'
            f'</i>{escape(name)}</div>'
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
        + _tiles(p) + _spend(p), unsafe_allow_html=True)
    for f in p.flags:
        st.warning(f)
    body = "".join(_line(l) for l in p.lines) or '<div class="rc-empty">No products found.</div>'
    body += _chips("Not found on Instamart", p.missing, "missing")
    body += _chips("Dropped to fit the budget", p.dropped_optional)
    body += _chips("Skipped · you probably have these", p.skipped_pantry)
    st.markdown(body, unsafe_allow_html=True)


def _review(plan, demo: bool) -> str:
    rows = ""
    for c in plan.changes:
        what = (f"new · ×{c.after}" if c.before == 0 else f"already in cart · {c.before} → {c.after}")
        cap = (' <span class="rc-badge flag">⚠ Swiggy allows only this many per order</span>'
               if c.capped else "")
        rows += f'<li><b>{escape(c.name)}</b> <span>{what}</span>{cap}</li>'
    kept = ""
    if plan.kept:
        names = ", ".join(escape(i.name) for i in plan.kept[:6]) + ("…" if len(plan.kept) > 6 else "")
        kept = (f'<div class="rc-kept">Already in your cart and left as it is ({len(plan.kept)}): '
                f"{names}</div>")
    total = sum(i.quantity for i in plan.final)
    where = "your demo cart (pretend; your real Swiggy cart isn't touched)" if demo else "your Instamart cart"
    return (f'<div class="rc-review"><div class="rc-review-h">Review before adding to {where}</div>'
            f'<ul>{rows}</ul>{kept}<div class="rc-review-f">After this, the cart will have {total} '
            "items. Nothing changes until you confirm. Checkout and payment stay in the Swiggy app.</div></div>")


def _cart_actions(cart: CartActions, r, demo: bool) -> None:
    st.markdown('<div class="rc-label rc-how">Your Instamart cart</div>', unsafe_allow_html=True)
    done = st.session_state.get("cart_done")
    if done is not None:
        if done.ok:
            n = sum(i.quantity for i in done.after)
            msg = (f"✓ Added to your demo cart (pretend). It now has {n} items; your real Swiggy cart wasn't "
                   "touched." if demo else
                   f"✓ Added to your Instamart cart. It now has {n} items. Open the Swiggy app to check out "
                   "and pay.")
            st.markdown(f'<div class="rc-done">{msg}</div>', unsafe_allow_html=True)
        for p in done.problems:
            st.warning(p)
        for n in done.notes:
            st.warning(n)
        return
    plan = st.session_state.get("cart_plan")
    if plan is None:
        st.markdown('<div class="rc-sub">Want these in your cart? You\'ll see exactly what changes before '
                    "anything is added.</div>", unsafe_allow_html=True)
        if st.button("Add to my Instamart cart…", key="cart_add"):
            with st.spinner("Reading your Instamart cart…"):
                plan, notes = cart.preview(r.proposal.lines)
            if plan is None:
                for n in notes or ["Couldn't read your Instamart cart; nothing was changed."]:
                    st.warning(n)
                return
            st.session_state.cart_plan = plan
            st.rerun()
        return
    st.markdown(_review(plan, demo), unsafe_allow_html=True)
    ok, cancel, _ = st.columns([2.2, 1, 2])
    if ok.button("Confirm: add to cart", key="cart_confirm", type="primary"):
        with st.spinner("Adding to your Instamart cart…"):
            st.session_state.cart_done = cart.apply(plan)
        st.session_state.pop("cart_plan", None)
        st.rerun()
    if cancel.button("Cancel", key="cart_cancel"):
        st.session_state.pop("cart_plan", None)
        st.rerun()


def render_page(run: Callable, demo: bool = False, cart: CartActions | None = None) -> None:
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
    if clicked or st.session_state.pop("run_now", False):
        if not (text or "").strip() and not typed:
            st.info("Type a dish, or tap one of the examples.")
            return
        with st.spinner("Searching Instamart…"):
            st.session_state.result = run(text or "your list", typed or None, pantry)
        st.session_state.pop("cart_plan", None)    # a new cart means a new review
        st.session_state.pop("cart_done", None)
    r = st.session_state.get("result")
    if r is None:
        st.markdown(_how_it_works() + '<div class="rc-foot">Recipe Cart searches Instamart and changes nothing '
                    "unless you ask it to add items to your cart and confirm. Checkout and payment stay in the "
                    "Swiggy app. Powered by Instamart.</div>", unsafe_allow_html=True)
        return
    if r.proposal:
        _cart(r)
    if r.address_needs_confirmation:
        st.warning("Using Swiggy's first-ranked saved address; check it in the app before ordering.")
    for n in r.notes:
        st.warning(n)
    if cart and r.proposal and r.proposal.lines:
        _cart_actions(cart, r, demo)
    st.markdown(f'<div class="rc-foot">{r.calls} Swiggy calls · {r.seconds:.1f}s · Nothing is added '
                "to your Swiggy cart unless you confirm; checkout and payment stay in the Swiggy app. "
                "Powered by Instamart.</div>", unsafe_allow_html=True)
