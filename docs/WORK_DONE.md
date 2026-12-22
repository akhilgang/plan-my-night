# Recipe Cart: what has been done

Last updated 2026-12-20. Branch: `claude/confident-sagan-bdc53r`.

## In one line

Type a dish ("paneer butter masala for 4, under ₹600") and get a priced Swiggy Instamart cart with real products, pack counts and photos. You can then add it to your own Instamart cart after a review and confirmation step. Paying stays in the Swiggy app.

## How it got here

1. **Plan My Night** (first project): a Bengaluru evening planner on Swiggy's Food, Instamart and Dineout servers. It ran its 10-prompt eval, but it relied on too many moving parts. It was scrapped, and the code is kept in `docs/archive/plan-my-night/`.
2. **Recipe Cart** (current project): it keeps the Swiggy and Groq connection code and does one job well, turning a dish into a cart.

## What was built

| Part | What it does | Where |
|---|---|---|
| Dish → ingredients | One Groq request per dish (free tier) returns a typed ingredient list. A built-in 22-dish recipe book covers the case where Groq is unavailable. Pantry items (salt, oil, spices) are left out. | `recipe_cart/dishes.py`, `recipe_cart/llm.py` |
| Product matching | Rule-based: spelling clean-up, phrase exclusions (no face cream for "cream", no chilli paste for "green chilli"), aliases, combo-pack and unit checks | `recipe_cart/match.py`, `config/match.yaml` |
| Pack counts and budget | Works out how many packs cover the quantity (g/ml interchangeable). Steps down to cheaper picks to stay under a budget. Flags the minimum order. | `recipe_cart/packs.py`, `recipe_cart/cart.py` |
| Swiggy connection | OAuth login. Read-only Instamart search. Stops at the first 429 (rate limit), no retry loops. The address id never leaves the code. | `recipe_cart/swiggy/` |
| Add to cart | Reviews the merge with your current cart, then you confirm. Before writing it re-reads the cart and aborts if anything changed, and after writing it re-reads to check. Never calls checkout, clear cart or payment, and never retries a write. | `recipe_cart/swiggy/cart_writer.py` |
| Web app | Streamlit page with hand-drawn SVG ingredient art, real product thumbnails (about 1.7 KB each), a spend breakdown bar, an illustrated first screen and add-to-cart with confirmation | `app/` |
| Demo mode | Runs the whole app on recorded Instamart data, with no login and no live calls | `RECIPE_CART_REPLAY=1` |
| CLI and eval | `scripts/cart.py "dish"` and a 10-dish eval that stops at the first 429 | `scripts/` |

## Results

**Tests:** 245 unit and integration tests pass, plus 4 end-to-end browser flows in Playwright (first screen, two dish flows, add-to-cart review → confirm).

**Live evals:** 10 dishes each, against real Instamart.

| | Run 1 (00:06 UTC) | Run 2, after fixes (00:11 UTC) |
|---|---|---|
| Carts with products | 10/10 | 10/10 |
| Median time per dish | 3.7 s | 3.7 s |
| Paneer butter masala, ₹600 budget | ₹246, 2 items missing | ₹565, nothing missing |
| Notable wrong pick | NIVEA face cream for "cream" | fixed |

Full reports are in `docs/eval/`.

## Downloadables

| File | What it is |
|---|---|
| `docs/blog/recipe-cart.md` | The blog post (about 3,200 words) in Markdown |
| `docs/blog/medium/post.html` | Medium-ready copy. Open it in a browser, copy everything and paste it into a new Medium story. Then upload each image where the text says "IMAGE n". |
| `docs/blog/medium/img/` | The 7 numbered images for the Medium post |
| `docs/img/architecture.png` | Architecture diagram (source: `docs/architecture.html`) |
| `docs/img/ui_*.png` | App screenshots: first screen, dish flows, add-to-cart review and done, demo and live |
| `docs/eval/*.md` | The two live eval reports |
| `docs/design/ui-critique.md` | Two rounds of UI design critique |
| `README.md` | Setup and run instructions |

## How to run

```bash
uv sync
```

```bash
RECIPE_CART_REPLAY=1 uv run streamlit run app/streamlit_app.py
```

For live mode, log in with `uv run python scripts/auth_login.py --start` and then `--finish <redirect URL>`. Run `GROQ_API_KEY=... uv run streamlit run app/streamlit_app.py`.

## Not done yet

- **Live add-to-cart test against your real cart.** Swiggy has returned 429 (rate limited) since about 01:00 UTC on 20 Dec, even with a fresh login token (valid until 25 Dec). The block is on the account, probably from about 270 test calls made earlier that day. When it clears, run the read-only check below. It changes nothing.

  ```bash
  uv run python scripts/live_cart_check.py
  ```

  Then, if you want, run it with `--write`. That adds one pack of green chilli (about ₹9), which you then remove in the Swiggy app.
- **Live photos.** The fallback for products with no photo of their own (taking one from a sibling pack size) is tested on recorded data, but hasn't been checked live because of the rate limit.
- **Medium publishing is manual.** Posting directly needs a Medium integration token, and that route was dropped.

## Safety rules the code follows

- The only write is `update_cart`, and only after you click Confirm. It never calls checkout, payment or clear cart.
- Automated tests never touch a real cart.
- No API keys, Swiggy tokens, address ids or real cart contents are committed. Every commit was checked with a grep for keys.
- Screenshots of your purchase history ("your usual" items) are only ever made from synthetic demo data.
