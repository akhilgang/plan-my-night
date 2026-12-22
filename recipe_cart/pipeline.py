"""Dish request -> priced Instamart cart proposal. Read-only: nothing is added to a cart."""
from __future__ import annotations

import time
from dataclasses import dataclass, field

from recipe_cart.cart import build_cart
from recipe_cart.dishes import (MAX_ITEMS, DishNotFound, ingredients_for, parse_request,
                                parse_typed, split_pantry)
from recipe_cart.evidence import Evidence
from recipe_cart.match import MatchRules, options_from_search, rank
from recipe_cart.schemas import CartProposal, DishRequest, Ingredient
from recipe_cart.search import go_to_spins, search_all
from recipe_cart.swiggy.caller import InstamartCaller
from recipe_cart.swiggy.session import resolve_address


def _merge(items: list[Ingredient]) -> list[Ingredient]:
    """One line per (search, unit): LLMs sometimes list an item twice (e.g. as a garnish)."""
    out: dict[tuple[str, str], Ingredient] = {}
    for i in items:
        key = (i.search, i.unit)
        if key in out:
            prev = out[key]
            out[key] = prev.model_copy(update={"qty": prev.qty + i.qty, "optional": prev.optional and i.optional})
        else:
            out[key] = i
    return list(out.values())


@dataclass
class CartResult:
    request: DishRequest | None
    proposal: CartProposal | None
    notes: list[str] = field(default_factory=list)
    calls: int = 0
    rate_limited: bool = False
    address_needs_confirmation: bool = False
    seconds: float = 0.0
    evidence: Evidence | None = None


async def plan_cart(text: str, mcp, *, typed: str | None = None, groq=None,
                    models: list[str] | None = None, include_pantry: bool = False,
                    max_in_flight: int = 4, max_items: int = MAX_ITEMS) -> CartResult:
    t0 = time.perf_counter()
    dish, servings, budget = parse_request(text)
    notes: list[str] = []

    if typed:
        request = DishRequest(dish=dish or "your list", servings=servings,
                              items=parse_typed(typed), source="typed")
    else:
        try:
            request = await ingredients_for(text, groq=groq, models=models, max_items=max_items)
        except DishNotFound as e:
            return CartResult(None, None, [str(e)], seconds=time.perf_counter() - t0)

    buy, skipped = split_pantry(_merge(request.items), include_pantry)

    caller = InstamartCaller(mcp)
    done = lambda proposal, **kw: CartResult(  # noqa: E731
        request, proposal, notes + caller.notes, caller.calls, caller.rate_limited,
        seconds=time.perf_counter() - t0, evidence=caller.evidence, **kw)

    address = await resolve_address(caller)
    if not address.address_id:
        if not caller.rate_limited:
            notes.append("No saved Instamart address; add one in the Swiggy app first")
        return done(None)

    go_to = await go_to_spins(caller)
    results = await search_all(caller, buy, max_in_flight)
    rules = MatchRules.load()
    unchecked = [i for i in buy if results.get(i.search) is None]
    if unchecked:  # a failed search is not proof the item isn't sold
        notes.append("Search failed, not checked: " + ", ".join(i.name for i in unchecked))
    picks = [(i, rank(i, options_from_search(results[i.search], go_to), rules))
             for i in buy if results.get(i.search) is not None]
    proposal = build_cart(request.dish, request.servings, picks, budget=budget, skipped_pantry=skipped)
    if caller.rate_limited:
        notes.append("Some items weren't searched because of the rate limit; try again later")
    return done(proposal, address_needs_confirmation=address.needs_confirmation)
