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

### Phase 1 live results (2026-12-14)

- **Live count is 63, not 62.** Instamart exposes `add_gift_pack_to_cart`, which is in the gift-packs
  blog post but not in the docs reference index. `list_tools.py` flagged it as UNCLASSIFIED, so it was
  blocked as a write until I classified it (write, gate-only, since it changes the cart). Lesson: diff
  against the live `tools/list`, never trust a hard-coded count.
- **The servers publish MCP annotations** (`readOnlyHint`, `destructiveHint`, `idempotentHint`,
  `openWorldHint`) on all 63 tools. They disagreed with my first registry on 8 tools:
  `check_payment_status` (x4) and `report_error` (x4) are `readOnlyHint=false`. That's right: the
  payment poll can finalize an order, and `report_error` creates a report. Both are reclassified as
  writes, and a test now keeps the registry in line with the live annotations.
- **Final split:** 35 read / 28 write. Specialists get 19 discovery tools in total (Food 4,
  Instamart 3, Dineout 3, Scenes 7). None of them can write.
- **Remote auth works:** `--start` → phone + OTP in the user's browser → paste the localhost
  redirect URL → `--finish`, well within the 120 s code lifetime. The token response had no `scope` field.
- Server versions: food 0.1.0, instamart 1.0.0, dineout 0.1.0, scenes 0.1.0.

## Phase 2: specialists (2026-12-14)

**Design: the LLM picks IDs, code copies the numbers.** Each specialist (Haiku 5.5, effort `low`) gets
only its server's discovery tools and ends by calling `submit_selection` with IDs. `core/hydrate.py`
then looks those IDs up in the recorded tool results (`core/evidence.py`) and fills in every price,
time, coordinate and ETA. Unknown IDs are rejected and counted, which gives a hallucination metric.
Date and time-window rules are also enforced in code, not trusted to the LLM.

**Privacy by construction:** the specialists never see the user's address id. `addressId` (Food/Instamart)
and `latitude`/`longitude` (Scenes/Dineout) are removed from the tool schemas the model sees and injected by
code. `get_addresses` runs once per session in code (as the rate-limits doc asks).

Things that broke and how I fixed them:
- **Dineout `get_available_slots` returns its slots in `_meta`, not `data`.** The docs' output schema
  says `data.slots`; live, `structuredContent` holds only `{restaurantId, date, message, lat, lng}` and
  the 336 slots sit in the result's `_meta.slots`. `read_tool_data` now merges `_meta` payload keys
  (data wins; widget keys skipped).
- **Scenes show times are UTC.** `timeRange.startTime` is `…T07:00:00Z` for a 12:30 PM IST show.
  Use `show_time_unix` and convert to IST; a test pins the +05:30 offset.
- **Dineout restaurant coordinates are hidden in a maps URL.** The top-level `latitude`/`longitude` of
  `get_restaurant_details` just echo the query. The restaurant's own position is only in
  `locationMapUrl`'s `destination=` parameter. Without parsing it, "dinner within 1 km of the venue" can't
  be computed.
- **Prices come in four formats:** `"₹1000 for two"` strings (Dineout), protobuf money
  `{units:"499", nanos:0}` (Scenes), `{mrp, offerPrice}` (Instamart), plain ints (Food). One `inr()`
  parser, with tests.
- **`get_addresses` returns the phone number** next to each address. It never goes into fixtures,
  traces or prompts.
- **Fixtures vs privacy:** Food results are around the user's home, and `your_go_to_items` is purchase
  history. `scripts/build_fixtures.py` blanks area/address fields in Food results and never saves
  go-to items (a synthetic go-to fixture is built from public search results).
- Sonnet 5.5 / Opus 5.5 reject forced `tool_choice`, so the loop uses `auto` and re-prompts once if
  the model ends without submitting. Invalid submits get an `is_error` tool result and a retry.

## Provider switch: Groq free tier (2026-12-17)

- No paid Claude key yet, so I added `core/llm.py`: a Groq client with the same `messages.create(...)`
  surface as the Anthropic SDK (Anthropic tool_use/tool_result <-> OpenAI tool_calls/tool). Specialists and
  the baseline run unchanged on either provider; `config/settings.yaml: provider` picks one.
  Default model: `openai/gpt-oss-120b`. Effort maps to `reasoning_effort`.
- Pydantic schemas use `$defs`/`$ref`; they're inlined before sending, to be safe on OpenAI-compatible servers.
- 429s honour `retry-after` / `x-ratelimit-reset-*`; a wait longer than 90 s raises instead of hanging.
- **Size check before running the baseline:** all 63 tool definitions with full descriptions are about
  138k characters (~35k tokens), sent on every request. Some sources list Groq's free cap for gpt-oss-120b
  at ~8k tokens/minute. If so, the original single-agent baseline can't run there at all, which is itself
  a result. `scripts/groq_models.py` reads the real per-account limits.
- The baseline intercepts every write tool (never sent to Swiggy) and counts it as a write attempt.
  `get_addresses` returns an opaque stub, so no personal data reaches the LLM provider.
- The "Swiggy" cloud environment got archived, so a new `plan-my-night` environment allows
  `mcp.swiggy.com` + `api.groq.com`.

## Agents measured, then dropped: the rule-based planner (2026-12-18)

What the free LLM tiers actually did (details in `docs/results.md`):
- **Groq free tier, 63-tool baseline:** HTTP 413 on all 10 prompts before a single tool call. Every free chat
  model is capped at 8,000 tokens/minute; one request with all tool definitions is ~26k tokens.
- **Groq, Phase 2 specialists:** 4 of 12 samples passed. Groq validates tool-call arguments server-side and
  returns HTTP 400 `tool_use_failed` instead of the call, so the loop can't feed the error back:
  `search_menu`'s `anyOf` still required the injected `addressId`/coordinates, and Dineout got `sortKey: null`.
  Instamart requests (~11k tokens) were over the per-minute cap.
- **OpenRouter free, Nemotron 3 Ultra:** the baseline ran (clean calls, no hallucinated ids) but 0 of 3
  prompts finished in 15 rounds, and the key's 50 free requests/day ran out on prompt 2.

So the main path became deterministic: four finders run fixed sequences of Swiggy read tools and pick IDs by
rule into the same Selection models the agents submitted; `core/hydrate.py` still builds every option from
recorded tool results. A pure solver (`core/solver.py`, 100 % covered) does time, distance and budget. Groq
stays only for one-shot JSON text jobs with code fallbacks: reading the sentence (form otherwise), the "why"
lines (template otherwise; rejected if they contain a number that isn't in the plan) and, when no event name
matches the interests, ranking event names. ≤ 3 Groq requests per plan; zero required.

Things that broke on the way:
- **Scenes events are city-wide.** The first live plan's venue was 5.4 km from Indiranagar, and Dineout had
  been searched around the area, so "dinner within 2 km of the venue" never held. Dineout now starts when
  Scenes finishes and searches each top venue by its locality (Scenes' `area`) at the venue's coordinates —
  Dineout's search is text matching, not nearest-first, so the query has to name the place.
- **Swiggy's gateway rate-limits without headers.** After a few debugging runs every call, including the
  session handshake, got 429 with no `Retry-After`. All planner calls now go through a 4-in-flight throttle
  (the rate-limits doc asks for reasonable concurrency), Dineout opens 3 restaurants per venue, and the CLI
  prints one line instead of a traceback.
- **Groq JSON mode sometimes returns empty content** on gpt-oss (reasoning tokens use up the budget). The
  JSON helper moves to the next free model on 413/429/5xx or non-JSON instead of failing.
- **Dinner slots without a deal were dropped** by the old hydrator, leaving restaurants with no slots. A deal
  is now preferred, not required.
