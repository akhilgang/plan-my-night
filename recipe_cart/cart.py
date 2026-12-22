"""Turn ranked product picks into a priced cart (pure).

Every price and pack size comes from a search result; ingredient quantities are
suggestions used only to count packs. Over budget: drop optional items, then switch
lines to their cheapest option (flagged, never silent), then report the gap.
"""
from __future__ import annotations

from recipe_cart.packs import packs_needed
from recipe_cart.schemas import CartLine, CartProposal, Ingredient, ProductOption

MIN_ORDER_INR = 99


def _line(ing: Ingredient, o: ProductOption) -> CartLine:
    flags = []
    n = packs_needed(o.pack, ing.qty, ing.unit)
    if n is None:
        n = 1
        flags.append("check quantity")
    elif o.max_quantity and n > o.max_quantity:
        n = o.max_quantity
        flags.append(f"only {n} per order: covers less than {ing.qty:g} {ing.unit}")
    return CartLine(ing, o, n, round(n * o.price, 2), flags)


def _fmt(x: float) -> str:
    return f"{x:,.0f}" if float(x).is_integer() else f"{x:,.2f}"


def build_cart(dish: str, servings: int,
               picks: list[tuple[Ingredient, list[ProductOption]]],
               budget: float | None = None,
               skipped_pantry: list[Ingredient] | None = None,
               min_order: float = MIN_ORDER_INR) -> CartProposal:
    lines, missing, options = [], [], {}
    for ing, ranked in picks:
        if not ranked:
            missing.append(ing)
            continue
        lines.append(_line(ing, ranked[0]))
        options[id(lines[-1])] = ranked

    total = lambda: round(sum(l.line_total for l in lines), 2)  # noqa: E731
    dropped: list[Ingredient] = []

    if budget is not None and total() > budget:
        for l in sorted((l for l in lines if l.ingredient.optional), key=lambda l: -l.line_total):
            if total() <= budget:
                break
            lines.remove(l)
            dropped.append(l.ingredient)

    if budget is not None and total() > budget:
        for i, l in enumerate(lines):
            if total() <= budget:
                break
            cheapest = min((_line(l.ingredient, o) for o in options[id(l)]),
                           key=lambda c: (bool(c.flags), c.line_total))  # covering lines first
            if cheapest.line_total < l.line_total:
                cheapest.flags.append(f"switched to cheaper option (was {l.product.name}, ₹{_fmt(l.line_total)})")
                lines[i] = cheapest

    flags = []
    t = total()
    if budget is not None and t > budget:
        flags.append(f"over budget by ₹{_fmt(t - budget)}")
    if lines and t < min_order:
        flags.append(f"below Instamart's ₹{_fmt(min_order)} minimum order")
    return CartProposal(dish, servings, lines, missing, list(skipped_pantry or []),
                        dropped, t, budget, flags)
