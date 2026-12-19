"""Recipe Cart page. `render_page(run)` takes the function that builds a cart, so tests can
drive it with recorded Instamart data and the app with live Swiggy."""
from __future__ import annotations

from typing import Callable

import streamlit as st

from recipe_cart.cart import _fmt

EXAMPLES = ["Paneer butter masala for 4, under ₹600", "Dal tadka for 2", "Egg fried rice for 2"]


def _cart(r) -> None:
    p = r.proposal
    src = {"groq": "Ingredients suggested by Groq", "recipe_book": "Ingredients from the recipe book",
           "typed": "Your ingredient list"}[r.request.source]
    st.subheader(f"{r.request.dish.capitalize()} · serves {r.request.servings}")
    st.caption(f"{src}. Quantities are suggestions; prices and pack sizes are Instamart's.")

    rows = ["| Ingredient | Product | Pack | Qty | Price |", "|---|---|---|---|---|"]
    for l in p.lines:
        tags = (["⭐ your usual"] if l.product.go_to else []) + [f"⚠️ {f}" for f in l.flags]
        name = l.product.name + (f"<br><small>{' · '.join(tags)}</small>" if tags else "")
        rows.append(f"| {l.ingredient.name} | {name} | {l.product.pack_text} | × {l.packs} "
                    f"| ₹{_fmt(l.line_total)} |")
    if p.lines:
        st.markdown("\n".join(rows), unsafe_allow_html=True)

    total = f"**Total ₹{_fmt(p.total)}**"
    if p.budget is not None:
        total += f" of ₹{_fmt(p.budget)} budget"
    st.markdown(total)
    for f in p.flags:
        st.warning(f)
    if p.missing:
        st.markdown("**Not found on Instamart:** " + ", ".join(i.name for i in p.missing))
    if p.dropped_optional:
        st.markdown("**Dropped to fit the budget:** " + ", ".join(i.name for i in p.dropped_optional))
    if p.skipped_pantry:
        st.markdown("**Skipped, you probably have these:** " + ", ".join(i.name for i in p.skipped_pantry))


def render_page(run: Callable) -> None:
    st.set_page_config(page_title="Recipe Cart", page_icon="🛒")
    st.title("Recipe Cart")
    st.caption("Type a dish, get a priced Instamart cart. Powered by Instamart.")

    text = st.text_input("What are you cooking?", key="dish", placeholder=EXAMPLES[0])
    own = st.toggle("I'll type the ingredients", key="own_list")
    typed = st.text_area("One per line: “paneer 400 g”, “eggs 6”", key="items") if own else None
    pantry = st.checkbox("Also buy salt, oil and spices", key="pantry")

    if st.button("Build my cart", key="go", type="primary"):
        if not (text or "").strip() and not typed:
            st.info("Try: " + " · ".join(EXAMPLES))
            return
        with st.spinner("Searching Instamart…"):
            r = run(text or "your list", typed or None, pantry)
        if r.proposal:
            _cart(r)
        if r.address_needs_confirmation:
            st.warning("Using Swiggy's first-ranked saved address; check it in the app before ordering.")
        for n in r.notes:
            st.warning(n)
        st.markdown(f"<small>{r.calls} Swiggy calls · {r.seconds:.1f}s · Nothing is added to your "
                    "Swiggy cart; open Instamart to order.</small>", unsafe_allow_html=True)
