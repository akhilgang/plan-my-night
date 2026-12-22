# Recipe Cart

Type a dish, get a priced Instamart cart for it.

> "Paneer butter masala for 4, under ₹600" → paneer, fresh cream, tomato purée, butter… with pack counts,
> Swiggy's own prices, what's out of stock and what you probably already have.

**Status:** built and tested on recorded Instamart data; live run pending (Swiggy rate limit).
Design: `docs/superpowers/specs/2026-12-19-recipe-cart-design.md`.

## How it works
1. **Dish → ingredients.** Groq's free tier (one JSON request) or, with no key, the built-in recipe book.
   Quantities are suggestions, used only to pick a pack size.
2. **Pantry filter.** Salt, oil and common spices are skipped unless you turn them on.
3. **Instamart search.** One `search_products` per ingredient, at most 4 in flight, your usual brands first.
4. **Match and price (pure code).** Name must contain the ingredient, no snacks or flavoured swaps, in stock;
   cheapest per unit; pack count from the pack size. Every price and pack size comes from a tool result.

Nothing is added to your Swiggy cart unless you review and confirm it in the app; checkout and payment stay in the Swiggy app. Powered by Instamart.

## Setup

    uv sync
    uv run python scripts/auth_login.py --start     # then --finish <redirect URL> (headless)
    uv run pytest -q

    uv run python scripts/cart.py "paneer butter masala for 4 under 600"
    uv run python scripts/cart.py "dinner for 2" --items "paneer 400 g, fresh cream 200 ml, eggs 6"
    uv run streamlit run app/streamlit_app.py
    RECIPE_CART_REPLAY=1 uv run streamlit run app/streamlit_app.py   # demo: recorded Instamart data, no login
    NODE_PATH=$(npm root -g) node tests/e2e/happy_flows.js            # 2 end-to-end UI flows (demo); LIVE=1 for live

## Streamlit Community Cloud

- Set the app secret `SWIGGY_OAUTH_REDIRECT = "https://recipe-to-cart.streamlit.app/"` (or use the default).
- Optional: add `GROQ_API_KEY = "..."` to suggest ingredients for dishes outside the built-in recipe book.
- Open the app and choose **Log in with Swiggy** in the sidebar, then finish login on Swiggy and return to the app.
- Swiggy tokens and PKCE state are held in that browser's Streamlit session. Each browser/user must log in separately; a new session may need to log in again.
- Do not paste Swiggy access or refresh tokens into Community Cloud Secrets. Refresh tokens rotate and are updated in session storage.
    uv run python scripts/run_cart_eval.py        # 10 dishes, stops at the first rate limit

![Architecture](docs/img/architecture.png)

Blog draft: `docs/blog/recipe-cart.md` · UI critique: `docs/design/ui-critique.md`

## Layout
- `recipe_cart/` — `dishes.py` (request → ingredients), `search.py`, `match.py` (pick products),
  `packs.py` (pack sizes), `cart.py` (pack counts, budget), `pipeline.py`, `render.py`;
  `swiggy/` (OAuth, MCP client, read/write registry, `caller.py` for read-only search, `cart_writer.py` for confirmed add-to-cart, `session.py`), `llm.py` (optional Groq)
- `config/` — `settings.yaml`, `recipes.yaml` (22 dishes), `pantry.yaml`, `match.yaml` (exclusions, aliases)
- `app/` — Streamlit page
- `scripts/` — `cart.py`, `run_cart_eval.py`, `auth_login.py`, `list_tools.py`, `groq_models.py`, `build_fixtures.py`
- `docs/archive/plan-my-night/` — the previous project (an evening planner) and its write-up
