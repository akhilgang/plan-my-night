# Build log

Running notes, kept for the "things that broke and how I fixed them" section of the post.

## Phase 0–1 (2026-12-14)

- **Docs host was blocked by the sandbox network.** `mcp.swiggy.com` had to be added to the
  environment allowlist before I could read `llms.txt` or reach the servers.
- **Docs vs. brief: limits differ from what I assumed.**
  - Tool count confirmed at 62 (Food 20, Instamart 16, Dineout 11, Scenes 15).
  - Instamart `checkout` has no scheduling parameter, and no doc mentions scheduled delivery.
    So the morning order is "ready to order at 8 AM" (cart prepared, user-triggered), never "scheduled".
  - Food also has no future-scheduled delivery in v1 (combined recipe, Gotchas). Dessert at 10:30
    PM must be placed at that time, or with a reminder.
  - ₹99 Instamart minimum: confirmed (order-groceries recipe).
  - "Food builder orders capped at ₹1,000, COD only": **not found in the current docs**. Food now
    supports UPI via `get_payment_options`, and `fetch_food_coupons` filters to COD-compatible
    coupons. The cap is left as a config value until it's verified live.
  - `checkout` auto-defaults `paymentMethod` if omitted, so the Action gate must always pass it explicitly.
  - Order placement (`place_food_order`, `checkout`, `book_table`, `place_event_order`) is not
    de-duplicated server-side, so these are never retried automatically.
- **Auth:** DCR returns a shared public client id (`swiggy-mcp`). The redirect `http://localhost:8765/callback`
  is accepted. The auth code lives 120 s. In a remote sandbox the redirect can't reach us, so
  `auth_login.py` has a two-step `--start` / `--finish <url>` mode.
- **Tracing vs. compliance:** the Data & compliance page says to log only what debugging needs, not
  full request/response bodies. The tracer hashes IDs, addresses and coordinates, and stores result
  sizes, not bodies.
- **Attribution:** the brand guidelines cover Swiggy (Food), Instamart and Dineout, with one badge per
  service next to its own results. There is none for Scenes. A single global footer is explicitly not enough.
