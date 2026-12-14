# Plan My Night — project spec (original brief, condensed)

One sentence ("Date night Saturday, Indiranagar, 2 people, ₹2,500 total, we like stand-up comedy")
→ 2–3 complete evening plans using all four Swiggy MCP servers:

| Step | Server | Example |
|---|---|---|
| Main event | Scenes | Stand-up 8:00–9:30 PM, ₹1,000 for 2 |
| Dinner before/after | Dineout | Table for 2 at 6:30 PM, ≤1 km from venue, with a deal |
| Late craving at home | Food | Dessert at 10:30 PM |
| Next-morning breakfast (always) | Instamart | Greek yogurt + fruits + dark chocolate, 8:00–9:00 AM |

Each plan: timeline, cost breakdown vs budget, "why this plan" line. Nothing is booked/ordered without explicit confirmation.

## Architecture
1. Intent parser (LLM) → `NightRequest` {budget, area, party, date, time_window, vibe, prefs}
2. Orchestrator (LLM, only `delegate_to_*` tools) → parallel fan-out (`asyncio.gather`) to 4 specialists,
   each holding ONLY its server's read tools, returning typed Pydantic models.
3. Plan solver — deterministic Python, not an LLM (time fit, budget fit, distance, ranking → top 3).
4. Narrator (LLM) — 2 lines per plan, facts from the plan object only.
5. UI (Streamlit) — plan cards, timeline, cost bar, Powered-by attribution.
6. Action gate — the only place write tools exist. DEMO_MODE=true stops at the cart. UPI flow
   (place → poll check_payment_status → confirm_order) behind a flag.
Cross-cutting: JSONL tracer, cache, local OAuth token store, cost/latency counters.

## Morning basket
- yogurt (plain/Greek), 2–3 fruits, one dark chocolate (≥70% if available); quantities scale with party.
- `your_go_to_items` first, then `search_products`; best in-stock match + one alternate per category;
  out of stock → say so, no unrelated swaps.
- Default window 8–9 AM (UI-editable). Instamart can't schedule → prepare cart at night, show
  "Place morning order" button + local reminder; label "ready to order at 8 AM", never "scheduled".
- Under ₹99 → add more fruit and say what was added. Counts toward budget; own cost-bar segment.
- `config/morning_basket.yaml` holds items, qty/person, cocoa %, yogurt type.

## Key design decisions (the blog story)
1. Each specialist sees only its own server's tools (baseline: one agent with all 62 tools).
2. Read/write tool split; writes only in the Action gate.
3. Timing and money solved in code; every number shown comes from a tool result.
4. Typed handoffs (Pydantic), never free text.

## Stack
Python 3.12 + uv · `mcp` SDK (streamable HTTP) · Anthropic SDK · models in config
(sonnet-5-5 orchestrator/narrator, haiku-5-5 specialists/intent) · Pydantic v2 · Streamlit ·
JSONL tracer + viewer page · pytest (solver real tests; MCP via recorded, scrubbed fixtures).

## Ground rules
- Use real URLs/tool names/schemas from https://mcp.swiggy.com/builders/llms.txt; ask if unclear.
- OAuth 2.1 PKCE, tokens in keyring or gitignored `.secrets/`; never print/commit tokens; scrub
  address IDs and order history from fixtures/screenshots.
- Never place a real order/booking/payment without asking in chat first, even with DEMO_MODE=false.
- Rate-limit backoff + cache; no scraping; no competitor comparisons; "Powered by" attribution;
  all prices/slots/ETAs from tool results.
- Work in phases; after each, show what works and wait for go-ahead.

## Phases
0 Scaffold · 1 Connect (auth, list_tools → docs/tools_snapshot.json, registry from live list) ·
2 Specialists (EventOption, TableOption, DeliveryOption, MorningBasket; 3 sample prompts each) ·
3 Baseline single agent with all tools, 10 fixed prompts; log wrong-tool calls, invalid args,
  hallucinated IDs, tokens, latency, cost → docs/results.md comparison ·
4 Intent + orchestrator + solver + narrator. Solver rules: dinner ends ≥30 min before event (or
  starts ≥15 min after); dinner within configurable km; delivery timed for home arrival; morning
  basket always included in next-morning window; total (incl. basket) ≤ budget; if tight, cut dessert
  before basket. Rank: budget fit → shortest travel → vibe match. Test: nothing fits, no slots, sold out. ·
5 UI (prompt box, 3 cards, 6 PM–midnight timeline + "Tomorrow 8 AM" marker, basket card with swap +
  time picker, budget bar split by server, attribution, DEMO_MODE toggle; trace tree page) ·
6 Action gate (event cart → table → food cart → morning cart, per-step confirm; DEMO stops at cart;
  UPI flow behind flag; handle documented errors) ·
7 Blog assets (results.md, architecture.md Mermaid, scrubbed trace snippet script, README with
  tools + attribution, build_log.md with 5 "things that broke").

## Definition of done
3 valid plans < 20 s, every number traceable to a tool result · every plan has a valid morning
basket ≥ ₹99 or flags out-of-stock · solver ≥ 90% coverage · results.md with real numbers ·
grep check: no secrets/personal data · DEMO_MODE default on; no transaction without explicit confirm.
