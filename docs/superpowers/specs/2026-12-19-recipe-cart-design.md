# Recipe Cart: design

*Replaces Plan My Night (scrapped 19 Dec 2026). Its code is in git history up to `a12715d`; its write-up is archived in `docs/archive/plan-my-night/`.*

## Intent

You type a dish and get back a priced Instamart cart for it, built from Swiggy's own products and prices:

> "Paneer butter masala for 4, under ₹600"
> → paneer 200 g ×2, fresh cream 200 ml, tomato purée, butter 100 g … **₹486 of ₹600**, 2 pantry items skipped, 1 item out of stock.

**Why this project.** Plan My Night showed two things:
- Instamart was the one server that worked on every live run.
- The AI earned its keep only at the edges of the app.

Recipe Cart is built around both. The AI turns a dish into an ingredient list. Code picks products, pack counts and totals.

## Goals
- One sentence or a typed ingredient list in; one cart proposal out, in under 10 s.
- Every price, pack size and stock state comes from an Instamart tool result. Nothing comes from the model.
- It works with no AI key: a built-in recipe book of about 20 dishes, plus a typed ingredient list.
- It is gentle on Swiggy: about 10 calls per dish (handshake + addresses + go-to items + 1 search per ingredient).

## Non-goals (v1)
- Placing the order or writing to the Swiggy cart. Read-only, as before. The cart write tools stay blocked by the registry.
- Meal plans for a week, nutrition, or recipes with steps.
- Food, Dineout and Scenes.

## Anti-goals
- A cart that quietly swaps an ingredient for something else (asking for "paneer" and getting paneer tikka chips).
- Any quantity or price that looks exact but came from the AI.

## How it works

1. **Dish → ingredients** (`recipe_cart/dishes.py`).
   - Groq, one JSON request: `{dish, servings, items[{name, search, qty, unit, optional}]}`. Then a code check:
     - servings 1–12;
     - units g / ml / pcs;
     - qty > 0.
   - With no key, or a failed request: look the dish up in the built-in recipe book (`config/recipes.yaml`), scaled by servings.
   - A typed list like `"paneer 400g, cream 200ml"` skips both.
   - **Quantities are suggestions.** They are shown as editable and labelled "suggested". Their only job is choosing a pack size.
2. **Pantry filter** (`config/pantry.yaml`). Salt, sugar, oil, common whole and ground spices, and water are skipped by default, with a "you probably have these" line. Any of them can be turned back on.
3. **Search** (`recipe_cart/search.py`). One `search_products` per remaining ingredient, at most 4 in flight. Then one `your_go_to_items` call, used only to prefer your usual brands; it is never stored in fixtures.
4. **Match** (`recipe_cart/match.py`, pure). For each ingredient, a product qualifies only if all of these hold:
   - its name contains the ingredient's key word (singular or plural);
   - it isn't on the exclusion list (snacks, ready-to-eat, flavoured, masala mixes, chips, sauce/ketchup unless asked);
   - it's in stock.

   Qualifying products are ranked: your go-to items first, then best price per unit (from `unitLevelPrice`, or offer price ÷ pack size), then rating.
5. **Packs** (`recipe_cart/cart.py`, pure).
   - **Pack size** is parsed from `quantityDescription`: `"85 g x 6"`, `"1 kg"`, `"500 ml"`, `"7 Pieces"`, `"1 pc (approx 500 g)"`.
   - **Count** is the smallest number of packs that covers the suggested quantity, capped at `maxQuantity`.
   - **Unit mismatch** (pieces vs grams): buy 1 pack and flag "check quantity".
6. **Budget** (`recipe_cart/cart.py`). If the total is over budget:
   1. drop optional items;
   2. then switch to the cheapest qualifying product per item;
   3. then report what's still over.

   Instamart's ₹99 minimum is flagged.
7. **Output.** A `CartProposal`:
   - lines (ingredient → product, packs, price, per-unit price, go-to or not, source call);
   - missing items (none qualify / out of stock);
   - skipped pantry items;
   - total vs budget;
   - flags.

   Shown in the CLI (`scripts/cart.py`) and the Streamlit page (`app/`).

## Naming and layout

| Was | Now |
|---|---|
| project "Plan My Night", package `core/` | project "Recipe Cart", package `recipe_cart/` |
| `core/auth.py`, `mcp_clients.py`, `tool_registry.py`, `tool_results.py` | `recipe_cart/swiggy/{auth,client,registry,results}.py` |
| `core/finders/base.py` `Caller` | `recipe_cart/swiggy/caller.py` (Instamart only, injects `addressId`) |
| `resolve_context` (Food's `get_addresses`) | `recipe_cart/swiggy/session.py` (Instamart's own `get_addresses`) |
| `core/llm.py` (agent adapter + JSON helper) | `recipe_cart/llm.py` (JSON helper only) |
| `NightRequest`, `Plan`, `MorningBasket` … | `DishRequest`, `Ingredient`, `ProductOption`, `CartLine`, `CartProposal` |
| `config/areas.yaml`, `morning_basket.yaml` | `config/recipes.yaml`, `config/pantry.yaml`, `config/match.yaml` |
| `scripts/plan.py`, `run_planner_eval.py` | `scripts/cart.py`, `scripts/run_cart_eval.py` |

- **Deleted:** the agents, finders for Scenes/Dineout/Food, solver, narrator, planner, demo, areas, and the old app and scripts.
- **Kept:** OAuth, the 63-tool registry (it still blocks writes on every server), the tracer and Instamart fixtures.
- The GitHub repository keeps its name. Only you can rename it.

## Reused, proven pieces
- **Login:** OAuth PKCE + DCR, token store, `--start/--finish` headless login.
- **Read-only access:** `ScopedClient` allowlist, plus the registry built from the live `tools/list`.
- **Evidence:** every tool result is recorded, and every number is copied from those records.
- **Throttle:** at most 4 Swiggy calls in flight.
- **Groq JSON helper:** tries each model in turn, 15 s timeout, never required.

## Testing
- **Pure-function tests** for `match`, `cart` and pack parsing, built on the recorded Instamart shapes (`tests/fixtures/im_*.json`).
- **Pipeline test** with a fake MCP.
- **AppTest** for the page.
- **Live check** once Swiggy's rate limit clears:
  - record searches for 10 staples (paneer, cream, rice, eggs, tomato, onion, butter, curd, milk, chicken);
  - scrub them into fixtures;
  - run 10 dishes with `scripts/run_cart_eval.py`, which stops at the first 429.

## Left to the builder
- The exact exclusion words, the recipe book contents and the pantry list. They start small and grow from live searches.
