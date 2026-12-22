# Rule-based planner (no required LLM) — design

Date: 2026-12-18 · Status: approved in chat (sentence input with form fallback)

## Why

Plan My Night must work every day at zero running cost. The LLM-agent path doesn't:
- Groq free tier: 8k tokens/min and 100 requests/day per model. The 63-tool baseline (~26k tokens per request)
  can't run at all. Specialists pass 4 of 12 samples: Groq rejects malformed tool calls with HTTP 400, and
  Instamart requests (~11k tokens) are over the per-minute cap.
- OpenRouter free (Nemotron 3 Ultra): 50 requests/day; one baseline prompt uses ~15. None finished.

Swiggy MCP itself needs no key (OAuth login only). So the planner becomes deterministic code over the
Swiggy read tools. Groq stays only for small, single-request text jobs that each have a code fallback.

## Goals
- One sentence in → 2–3 complete evening plans (event → dinner → dessert at home → next-morning basket),
  using the solver rules already in `docs/spec.md` Phase 4.
- Works with **no** LLM key: if Groq is missing, over its limit, or returns junk, the user gets a form
  instead of the sentence box, plus templated "why" lines. Same plans either way.
- Every price, time, slot and ETA comes from a Swiggy tool result (existing hydrators enforce this).
- < 20 s for 3 plans on a warm session.

## Non-goals
- LLM tool calling of any kind (that's what failed).
- Booking/ordering (Action gate stays Phase 6, unchanged).
- Areas outside a configured list (v1: Bengaluru neighbourhoods in `config/areas.yaml`).

## Anti-goals (a failure even if it "works")
- A number on a plan card that isn't in a tool result.
- The app stops working because Groq is down or out of quota.
- Groq output reaching the solver without validation.

## Approaches considered
1. **Rule-based finders + solver; Groq optional for text (chosen).** Free, fast, reproducible. Free-text
   nuance is limited to what the parser and keyword/vibe matching catch.
2. **Local model (Ollama) running the existing agents.** No key, but needs the user's own machine with
   enough RAM/GPU; small models handle tools poorly. Rejected for the main path.
3. **Offline demo on recorded fixtures only.** No network at all, but data goes stale. Kept only as the
   test fixture set, not a product mode.

## Design

```
sentence ──► intent (Groq JSON, validated) ──► NightRequest ◄── form (fallback / edit)
                                                   │
               ┌──────────────┬───────────────────┼──────────────────┐
           scenes finder  dineout finder      food finder      instamart finder     (asyncio.gather)
               │ fixed Swiggy read calls → Evidence → rule picks IDs → existing hydrators
               └──────────────┴──────────┬────────┴──────────────────┘
                                         ▼
                              solver (pure code) → top 3 Plans
                                         ▼
                 narrator (Groq, 1 request, fact-checked) │ template fallback
                                         ▼
                              Streamlit cards / CLI
```

### 1. Intent (`core/intent.py`)
- Groq chat completion, JSON output against a slim schema: area, date (ISO), party_size, budget_inr,
  time_window, vibe[], dinner_prefs[], dessert_prefs[], want_dinner, want_dessert. ~1k tokens, 1 request.
  Today's date (IST) and the allowed area names go in the prompt.
- Code validates: area must be in `config/areas.yaml` (gives lat/lng — the LLM never supplies coordinates);
  date today..+14 days; party 1–10; budget > 0. Any failure or missing field → the form, pre-filled with
  whatever did validate, with the bad fields marked.
- No key / 429 / 5xx / bad JSON → the form, empty.

### 2. Finders (`core/finders/{scenes,dineout,food,instamart}.py`)
Each finder runs a fixed sequence of that server's read tools through the existing `ScopedClient`,
records every result in `Evidence`, then picks IDs by rule and returns the **same Selection models** the
LLM used to submit (`EventSelection`, `TableSelection`, `DeliverySelection`, `BasketSelection`). The
existing `core/hydrate.py` then builds the options, so the "numbers only from tool results" guarantee is
unchanged. Addresses and coordinates are injected as today.

Rules (field names to be confirmed against `tests/fixtures` in the plan):
- **Scenes:** query discovery per vibe keyword (fallback: a generic evening query); keep events in the
  area on the date; `list_event_shows` for the top ~6 by keyword match; keep shows starting inside the
  window, on sale, with inventory ≥ party; prefer a general-admission ticket; pick up to 3.
- **Dineout:** search by each cuisine pref (fallback: area name); keep ≤ `max_dinner_distance_km`; top ~6 by
  (cuisine match, rating, distance); `get_available_slots` for those in parallel; keep restaurants with any
  evening slot; pick up to 4.
- **Food:** `search_menu` per dessert pref (fallback "dessert"); group items by restaurant; keep in-stock;
  per restaurant 1–2 items scaled to party; prefer open, short ETA, low price; pick up to 3.
- **Instamart:** `your_go_to_items` first, then `search_products` per category query from
  `config/morning_basket.yaml`; per category best in-stock match (cocoa % parsed from the name for
  chocolate) + one alternate; nothing suitable → null, flagged.

### 3. Solver (`core/solver.py`, pure functions)
Implements spec Phase 4 exactly: dinner ends ≥ 30 min before the event or starts ≥ 15 min after it; dinner
within the configured km of the venue; dessert timed for home arrival; basket always included in the
next-morning window; total incl. basket ≤ budget; if tight, drop dessert before the basket. Rank: budget fit
→ shortest travel → vibe match. Returns up to 3 `Plan`s (new schema: timeline items, cost lines per server,
total, slack, flags) or a typed "nothing fits" reason (no events, no slots, sold out, over budget).

### 4. Narrator (`core/narrator.py`)
One Groq request for all plans, given only the plan objects; 2 lines each. Code rejects the output if it
contains any number (₹ amount, time, km) not present in the plan; then falls back to a template
("Comedy at {venue} at {time}, dinner at {restaurant} {km} km away, ₹{slack} under budget.").

### 5. Optional vibe matching
If Groq is available and a vibe has no keyword hits among event titles, one request ranks ≤ 20 event
titles against the vibe; output is a list of IDs already in Evidence, validated. Otherwise keyword match.
Built last; the planner is complete without it.

### 6. Front ends
- CLI `scripts/plan.py "<sentence>"` (or `--form` flags) prints the plans. Built first.
- Streamlit `app/streamlit_app.py`: sentence box; on intent failure, the form; 3 cards with timeline,
  cost bar split by server, why-lines, per-service "Powered by" badges. DEMO_MODE banner. No ordering buttons yet.

### Groq budget
2 requests per plan (intent + narrator), +1 when vibe matching runs. Default model `openai/gpt-oss-20b`
(separate 100/day quota from 120b; falls back to the other free chat models on 429). Settings:
`provider: groq` again; OpenRouter client kept but not default.

### What happens to the agent code
`core/agents/specialists.py`, the baseline script and the traces stay in the repo as the "why we dropped
agents" chapter; they're not on the main path and not deleted. Their tests keep passing.

## Testing
- Solver: unit tests for every rule and each "nothing fits" case; ≥ 90 % coverage (definition of done).
- Finders: run against recorded, scrubbed fixtures in `tests/fixtures` (record more with
  `scripts/build_fixtures.py` where missing); assert picks and that hydration rejects nothing.
- Intent/narrator: mocked Groq (httpx MockTransport, as in `tests/test_llm_groq.py`): good JSON, bad JSON,
  429, invented number → fallback paths.
- One live end-to-end run of the CLI on the 10 baseline prompts → `docs/results.md`.

## Left to the builder
Exact Swiggy response field names per rule (from fixtures), the `Plan` schema's shape, area list contents
(start with the areas already used: Indiranagar, Koramangala, HSR Layout, plus a few more with
coordinates), Streamlit layout details.
