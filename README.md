# Recipe Cart

Type a dish, get a priced Instamart cart for it.

> "Paneer butter masala for 4, under ₹600" → paneer, fresh cream, tomato purée, butter… with pack counts,
> Swiggy's own prices, what's out of stock and what you probably already have.

**Status:** early build. Design: `docs/superpowers/specs/2026-12-19-recipe-cart-design.md`.

## How it works
1. **Dish → ingredients.** Groq's free tier (one JSON request) or, with no key, the built-in recipe book.
   Quantities are suggestions, used only to pick a pack size.
2. **Pantry filter.** Salt, oil and common spices are skipped unless you turn them on.
3. **Instamart search.** One `search_products` per ingredient, at most 4 in flight, your usual brands first.
4. **Match and price (pure code).** Name must contain the ingredient, no snacks or flavoured swaps, in stock;
   cheapest per unit; pack count from the pack size. Every price and pack size comes from a tool result.

Read-only: nothing is added to your Swiggy cart or ordered. Powered by Instamart.

## Setup

    uv sync
    uv run python scripts/auth_login.py --start     # then --finish <redirect URL> (headless)
    uv run pytest -q

## Layout
- `recipe_cart/` — `swiggy/` (OAuth, MCP client, read-only registry, result parsing), `llm.py` (optional Groq JSON helper), `evidence.py`
- `config/` — `settings.yaml`
- `scripts/` — `auth_login.py`, `list_tools.py`, `groq_models.py`, `build_fixtures.py`
- `docs/archive/plan-my-night/` — the previous project (an evening planner) and its write-up
