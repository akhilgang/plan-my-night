# Rule-based Planner Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** One sentence (or a form) in → up to 3 complete evening plans from the four Swiggy servers, with no required LLM.

**Architecture:** Four deterministic finders call fixed sequences of Swiggy read tools, record results in `Evidence`, and pick IDs by rule into the existing Selection models; the existing `core/hydrate.py` builds options from those IDs. A pure solver combines options into ranked plans. Groq is used only for parsing the sentence, the "why" lines, and optional vibe ranking — one JSON request each, validated, with a code fallback.

**Tech Stack:** Python 3.12, uv, `mcp` SDK, Pydantic v2, httpx, Streamlit, pytest (+ pytest-asyncio, already configured).

**Spec:** `docs/superpowers/specs/2026-12-18-rule-based-planner-design.md` (rules from `docs/spec.md` Phase 4).

## Global Constraints

- No LLM tool calling anywhere on the main path. Groq calls are plain chat completions with JSON output.
- Every price, time, slot and ETA shown comes from a Swiggy tool result (via `core/hydrate.py`); Groq output never supplies a number or ID that isn't validated against data.
- The app works with no `GROQ_API_KEY`: sentence box → form; narrator → template. Same plans.
- Groq budget: ≤ 2 requests per plan (intent + narrator), +1 when vibe ranking runs.
- Solver: dinner ends ≥ 30 min before the event or starts ≥ 15 min after it; dinner within `max_dinner_distance_km` (2.0) of the venue; `travel_buffer_min` 20; total incl. morning basket ≤ budget; when over, drop dessert before the basket; rank budget fit → shortest travel → vibe match.
- Values live in `config/settings.yaml` `solver:` (existing keys plus `dinner_duration_min: 90`, `event_default_min: 120`).
- Read-only: finders use `ScopedClient` (read tools only). No booking/ordering code in this plan.
- `DEMO_MODE` default on; "Powered by Swiggy / Instamart / Dineout" badge next to each service's content (none for Scenes).
- 3 plans in < 20 s on a warm session.
- Never print or commit tokens, address IDs or the OpenRouter/Groq key.

## Review Focus

1. Area spelled differently ("indira nagar", "Indiranagar ", "HSR") → resolves via aliases in `config/areas.yaml`; unknown → form with area marked. Test in Task 1.
2. Event with no end time → solver assumes `event_default_min`. Test in Task 6.
3. Event venue or restaurant without coordinates → distance falls back to `distance_km_from_area`, plan flagged `"distance estimated"`. Test in Task 6.
4. One Swiggy server errors or times out → its finder returns no options with a note; plans still come back without that part (dessert/dinner), or a `NoPlan("no_events")` if Scenes fails. Test in Task 8.
5. Odd party sizes (3, 5) → dinner estimate uses `cost_for_two × ceil(party/2)`, tickets × party, dessert qty as hydrate already does. Test in Task 6.

---

### Task 1: Areas and request validation

**Files:**
- Create: `config/areas.yaml`, `core/areas.py`, `core/intent.py`
- Test: `tests/test_intent.py`

**Interfaces:**
- Produces: `resolve_area(name: str) -> tuple[str, float, float] | None` (canonical name, lat, lng);
  `class IntentDraft(BaseModel)` — every `NightRequest` field except `area_lat/area_lng/raw_prompt`, all optional;
  `validate_draft(draft: IntentDraft, raw: str, today: dt.date) -> tuple[NightRequest | None, dict[str, str]]` — second value maps field → problem (empty when valid);
  `AREAS: dict[str, dict]` loaded from yaml.

- [ ] **Step 1: Write `config/areas.yaml`** — Bengaluru: Indiranagar (12.9719, 77.6412), Koramangala (12.9352, 77.6245), HSR Layout (12.9116, 77.6474) — the coordinates already in `scripts/run_specialists.py` — plus Whitefield, Jayanagar, MG Road, Malleshwaram, JP Nagar, Bellandur, Marathahalli with coordinates; each entry has `aliases` (e.g. HSR Layout: ["hsr", "hsr layout"]; Indiranagar: ["indira nagar", "indiranagar"]).

- [ ] **Step 2: Write the failing tests**

```python
def test_resolve_area_aliases_and_case():
    assert resolve_area(" indira nagar ")[0] == "Indiranagar"
    assert resolve_area("HSR")[0] == "HSR Layout"
    assert resolve_area("Atlantis") is None

def test_validate_draft_ok():
    req, problems = validate_draft(IntentDraft(area="Koramangala", date=dt.date(2026,12,19), party_size=2, budget_inr=2500, vibe=["comedy"]), "raw", dt.date(2026,12,18))
    assert problems == {} and req.area_lat == 12.9352 and req.raw_prompt == "raw"

def test_validate_draft_reports_each_problem():
    req, problems = validate_draft(IntentDraft(area="Atlantis", date=dt.date(2027,3,1), party_size=None, budget_inr=0), "", dt.date(2026,12,18))
    assert req is None and set(problems) == {"area", "date", "party_size", "budget_inr"}
```

- [ ] **Step 3: Run** `uv run pytest tests/test_intent.py -v` → FAIL (import error).
- [ ] **Step 4: Implement** `resolve_area`, `IntentDraft`, `validate_draft`. Rules: area via `resolve_area`; date in `today .. today+14`; party 1–10; budget > 0. Lists default empty; `want_dinner/want_dessert` default True.
- [ ] **Step 5: Run** the tests → PASS; full suite still green.
- [ ] **Step 6: Commit** `git add config/areas.yaml core/areas.py core/intent.py tests/test_intent.py && git commit -m "Areas table and request validation"`

### Task 2: Groq JSON helper and sentence parsing

**Files:**
- Modify: `core/llm.py`, `config/settings.yaml`, `core/intent.py`
- Test: `tests/test_intent.py`, `tests/test_llm_groq.py`

**Interfaces:**
- Consumes: Task 1 `IntentDraft`, `validate_draft`, `AREAS`.
- Produces: `GroqClient.complete_json(models: list[str], system: str, user: str, max_tokens: int = 800) -> dict` — tries each model in order, moves to the next on 429/413, raises `LLMUnavailable` when all fail, on non-JSON, or when no key; `class LLMUnavailable(RuntimeError)`;
  `optional_groq() -> GroqClient | None` (None when `GROQ_API_KEY` unset);
  `async parse_sentence(text: str, today: dt.date, client: GroqClient | None, models: list[str]) -> tuple[NightRequest | None, IntentDraft, dict[str, str]]` — on `LLMUnavailable`/None client returns `(None, IntentDraft(), {"_": "llm_unavailable"})`.

- [ ] **Step 1: Settings** — `provider: groq`; add `groq_text_models: [openai/gpt-oss-20b, openai/gpt-oss-120b, qwen/qwen3.8-27b]`; add `solver.dinner_duration_min: 90`, `solver.event_default_min: 120`.
- [ ] **Step 2: Failing tests** (httpx `MockTransport`, pattern from `tests/test_llm_groq.py`):
  - `test_complete_json_falls_back_on_429`: first model 429 with `retry-after: 999`, second returns `{"choices":[{"message":{"content":"{\"a\":1}"}}]}` → `{"a": 1}`, and the request body for model 2 has `response_format == {"type": "json_object"}`.
  - `test_complete_json_bad_json_raises`: content `"not json"` → `LLMUnavailable`.
  - `test_parse_sentence_valid`: model returns `{"area":"indiranagar","date":"2026-12-19","party_size":2,"budget_inr":2500,"vibe":["stand-up comedy"]}` → request with `area == "Indiranagar"`, problems `{}`.
  - `test_parse_sentence_partial_prefills_form`: model omits budget → `req is None`, `draft.area == "indiranagar"`, `"budget_inr" in problems`.
  - `test_parse_sentence_no_client`: `client=None` → `problems == {"_": "llm_unavailable"}`.
- [ ] **Step 3: Run** → FAIL.
- [ ] **Step 4: Implement.** `complete_json` uses the existing `_post` with `response_format={"type":"json_object"}`, `max_wait_s` small (10) so a long `retry-after` moves to the next model instead of sleeping. System prompt for parsing: today's date (IST) and weekday, allowed area names, "relative days mean the next occurrence, including today", the JSON keys, "omit what the user didn't say". Draft parsed with `IntentDraft.model_validate` (ignore unknown keys); validation errors → field problems.
- [ ] **Step 5: Run** → PASS; full suite green.
- [ ] **Step 6: Commit** `git commit -m "Groq JSON helper with model fallback; sentence parsing with form fallback"`

### Task 3: Finder base and Scenes finder

**Files:**
- Create: `core/finders/__init__.py`, `core/finders/base.py`, `core/finders/scenes.py`
- Create: `tests/finders_fake.py` (fixture-backed fake MCP), `tests/test_finders.py`

**Interfaces:**
- Consumes: `ScopedClient`, `Evidence`, `hydrate.hydrate_events`, `specialists._hydrate` (import, don't copy), `specialists.resolve_context`.
- Produces:
  - `class Caller` in `base.py`: `Caller(mcp, server: str, req: NightRequest, ctx: dict)`; `async call(tool: str, args: dict) -> Any | None` — injects lat/lng (scenes, dineout) or addressId (food, instamart) exactly like `specialists._inject_*`, records into `self.evidence`, returns `None` and appends to `self.errors` on `ToolError`/transport error; `self.calls: int`.
  - `keyword_score(text: str, wants: list[str]) -> float` — share of want-words found in text (lower-case, words ≥ 3 chars), 0..1.
  - `async find_events(req, caller, cfg) -> EventSelection` in `scenes.py`.
  - `async run_finder(server: str, req, mcp, ctx, cfg) -> SpecialistResult` in `__init__.py` — dispatches to the four finders, hydrates via `_hydrate`, fills `tool_calls`, `latency_ms`, `notes` (errors joined), tokens 0.
  - `FakeMCP(responses: dict[tuple[str, str], Callable[[dict], Any]])` in tests, `async call(server, name, args=None, **kw)`; unknown → empty payload.

- [ ] **Step 1: Failing tests**
  - `test_caller_injects_and_records`: scenes `discover_events` call gets `latitude/longitude` of the request, evidence has 1 record, `calls == 1`.
  - `test_caller_tool_error_returns_none`: fake raises `ToolError("Invalid x")` → `None`, `errors == ["discover_events: Invalid x"]`.
  - `test_keyword_score`: `keyword_score("Stand-Up Comedy Night", ["stand-up comedy"]) == 1.0`; `keyword_score("Jazz", ["comedy"]) == 0`.
  - `test_find_events_from_fixtures`: fake serves `scenes_discover.json` and `scenes_shows.json`; request date 2026-12-20, window 10:00–23:59, party 2, vibe `["brunch"]` → selection has the show `100616488` of event `100116232`; `run_finder("scenes", …)` returns ≥ 1 option and `rejected == []`; the chosen ticket is not a "Kids" ticket when an adult ticket exists.
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement `find_events`:** `discover_events` once; candidate events = rows whose `date` text could include the request date (keep "onwards" rows and rows whose day matches); sort by `keyword_score(eventName, vibe)` desc (stable); `list_event_shows(eventId)` for the top 6 in parallel; for each show on the date, inside the window, `status == ENTITIES_DISCOVERY_STATE_ON_SALE`, choose the cheapest on-sale ticket with `availableInventory ≥ party_size`, skipping names containing "kid"/"child" unless no other; keep up to 3 events (one show each, earliest in window).
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `git commit -m "Finder base and rule-based Scenes finder"`

### Task 4: Dineout finder

**Files:** Create `core/finders/dineout.py`; Test `tests/test_finders.py`

**Interfaces:**
- Consumes: Task 3 `Caller`, `keyword_score`.
- Produces: `async find_tables(req, caller, cfg) -> TableSelection`.

- [ ] **Step 1: Failing test** `test_find_tables_from_fixtures`: fake serves `dineout_search.json`, `dineout_details.json`, `dineout_slots.json`; request date = the fixture slots' `dateStr`, window 18:00–23:59 → selection non-empty; `run_finder("dineout", …)` options all have ≥ 1 slot and `rejected == []`; the search call used `query` = first dinner pref (or area name when none) and **no `sortKey`/null args**.
- [ ] **Step 1b: Failing test** `test_hydrate_tables_keeps_slots_without_deals` in `tests/test_hydrate.py`: an evening slot with `deals: []` and inventory survives hydration with `deals == []`. (Today `hydrate_tables` drops it, which leaves restaurants with no slots; a deal is preferred, not required.)
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement:** in `hydrate_tables`, keep slots with no deals (`deals=[]`). Then one `search_restaurants_dineout` per dinner pref (max 2) else one with the area name, `limit: 15`; dedupe by id; keep `distance` ≤ `max_dinner_distance_km + 1` (venue unknown yet; solver enforces the real limit); rank by (cuisine `keyword_score`, rating, −distance); for the top 6 run `get_restaurant_details` and `get_available_slots(date)` in parallel; pick up to 4 that have any slot inside the window with inventory.
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `git commit -m "Rule-based Dineout finder"`

### Task 5: Food and Instamart finders

**Files:** Create `core/finders/food.py`, `core/finders/instamart.py`; Test `tests/test_finders.py`

**Interfaces:**
- Consumes: Task 3 `Caller`, `keyword_score`; `config/morning_basket.yaml` as `cfg`.
- Produces: `async find_delivery(req, caller, cfg) -> DeliverySelection`; `async find_basket(req, caller, cfg) -> BasketSelection`; `cocoa_pct(name: str) -> int | None`.

- [ ] **Step 1: Failing tests**
  - `test_find_delivery_from_fixtures`: fake serves `food_search_menu.json` for any query → up to 3 picks, each with 1–2 items from the same restaurant, all `inStock`; `run_finder("food", …)` `rejected == []`; the call args contain `addressId` from ctx and no `latitude`.
  - `test_cocoa_pct`: `"Amul Dark Chocolate 55%"` → 55; `"Lindt Excellence 70% Cocoa"` → 70; `"Amul Dark Chocolate"` → None.
  - `test_find_basket_from_fixtures`: fake serves `im_goto_synthetic.json` and `im_search_{yogurt,banana,apple,dark_chocolate}.json` by query keyword → yogurt chosen in stock, 2 distinct fruits, chocolate chosen; `run_finder("instamart", …)` basket `meets_min_order` and `rejected == []`.
  - `test_find_basket_nothing_in_stock`: all variations `isInStockAndAvailable: false` → categories `chosen_spin_id is None`, hydrated note "No yogurt in stock at your address".
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement.** Food: `search_menu` per dessert pref (max 2, default `["dessert"]`); group items by `restaurant_id`; keep `inStock`; restaurant score = (`keyword_score`, −`deliveryTimeMinutes`, −price); 1–2 cheapest matching items each; top 3. Instamart: `your_go_to_items` first, then `search_products` for each category's `queries` until a match is found; candidate = in-stock variation whose name matches the category (yogurt/curd; the fruit query word; "dark" + chocolate with `cocoa_pct ≥ min_cocoa_pct` preferred, else highest cocoa); prefer go-to brands; chosen + alternate; fruits: `pick` distinct queries.
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `git commit -m "Rule-based Food and Instamart finders"`

### Task 6: Plan schema and solver

**Files:** Modify `core/schemas.py`, `core/solver.py`; Test `tests/test_solver.py`

**Interfaces:**
- Consumes: `EventOption`, `TableOption`, `TableSlot`, `DeliveryOption`, `MorningBasket`, `NightRequest`, `hydrate.haversine_km`.
- Produces (in `schemas.py`):
  - `TimelineItem(kind: Literal["event","dinner","dessert","breakfast"], start: dt.datetime, end: dt.datetime | None, title: str, server: str)`
  - `CostLine(server: str, label: str, amount: int, estimate: bool, sources: list[str])`
  - `Plan(event, table: TableOption | None, slot: TableSlot | None, dessert: DeliveryOption | None, basket: MorningBasket, timeline: list[TimelineItem], costs: list[CostLine], total: int, budget: int, slack: int, travel_km: float | None, vibe_score: float, flags: list[str], why: str = "")`
  - `NoPlan(reason: Literal["no_events","no_tables","sold_out","over_budget","no_basket"], detail: str)`
  - `PlanResult(plans: list[Plan], no_plan: NoPlan | None, notes: list[str] = [])`
- Produces (in `solver.py`): `solve(req, events, tables, desserts, basket: MorningBasket | None, cfg: dict, vibe_scores: dict[str, float] | None = None) -> PlanResult`; helpers `pick_slot(table, event, cfg) -> TableSlot | None`, `dinner_distance_km(table, event) -> tuple[float | None, bool]` (bool = estimated), `costs_for(req, event, table, slot, dessert, basket) -> list[CostLine]`.

Cost rules: event = `price_per_person × party`; dinner = slot's best deal `booking_price` (estimate False) + `cost_for_two × ceil(party/2)` (estimate True); dessert = `est_total` (estimate True — fees unknown); basket = `total`.
Time rules: event end = `end` or `start + event_default_min`; pre-event slot needs `slot + dinner_duration_min ≤ start − 30`, latest such wins; else post-event slot `≥ end + 15`, earliest wins; dessert arrives `end + travel_buffer_min` (or after dinner when dinner is post-event); breakfast at the basket window start next day.

- [ ] **Step 1: Failing tests** (build options directly, no fixtures):
  - `test_pre_event_dinner_slot_respects_gap` (event 20:00; slots 18:00, 18:30, 19:00 → 18:00 chosen since 18:30+90 = 20:00 > 19:30).
  - `test_post_event_slot_when_no_pre` (event 19:00–21:00; slot 21:15 chosen, 21:10 rejected).
  - `test_event_without_end_uses_default` (Review Focus 2).
  - `test_dinner_too_far_is_dropped` (2.5 km) and `test_missing_coords_falls_back_and_flags` (Review Focus 3, flag `"distance estimated"`).
  - `test_over_budget_drops_dessert_before_basket`; `test_still_over_budget_gives_no_plan_over_budget`.
  - `test_odd_party_costs` (party 3: tickets × 3, dinner `cost_for_two × 2`) (Review Focus 5).
  - `test_rank_budget_then_travel_then_vibe` and `test_top3_distinct_events`.
  - `test_no_events`, `test_no_slots_gives_plan_without_dinner_flagged` when `want_dinner` (flag `"no table fits"`), `test_no_basket_gives_no_plan_no_basket`.
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement.** Enumerate event × (table, slot | None) × (dessert | None); "budget fit" = 0 if within budget else excluded; rank key `(travel_km or 99, -vibe_score, -slack)`; keep the best plan per event, top 3.
- [ ] **Step 4: Run** `uv run pytest tests/test_solver.py --cov=core.solver --cov-report=term-missing` → PASS, coverage ≥ 90 %. (Add `pytest-cov` to dev deps if missing.)
- [ ] **Step 5: Commit** `git commit -m "Plan schema and deterministic solver"`

### Task 7: Narrator

**Files:** Create `core/narrator.py`; Test `tests/test_narrator.py`

**Interfaces:**
- Consumes: Task 2 `complete_json`, `LLMUnavailable`; Task 6 `Plan`.
- Produces: `template_why(plan: Plan) -> str`; `numbers_ok(text: str, plan: Plan) -> bool`; `async narrate(plans: list[Plan], client, models) -> list[Plan]` (sets `why`; one request for all plans; per-plan fallback to template).

- [ ] **Step 1: Failing tests**
  - `test_template_why_uses_plan_facts` — contains the event title, restaurant name and `₹{slack}`.
  - `test_numbers_ok_rejects_invented_price` — "₹999" not in plan → False; "8:00 PM" when event starts 20:00 → True.
  - `test_narrate_falls_back_per_plan` — mocked Groq returns `{"why": ["ok text", "costs ₹12345"]}` for 2 plans → plan 0 keeps Groq text, plan 1 gets the template.
  - `test_narrate_no_client_uses_templates`.
- [ ] **Step 2–4:** run → FAIL, implement (allowed numbers = every integer and `H:MM`/`H PM` rendering of the plan's costs, total, slack, budget, party, times, km rounded to 1 dp), run → PASS.
- [ ] **Step 5: Commit** `git commit -m "Narrator with fact check and template fallback"`

### Task 8: Planner pipeline and CLI

**Files:** Create `core/planner.py`, `scripts/plan.py`; Test `tests/test_planner.py`

**Interfaces:**
- Consumes: `run_finder`, `solve`, `narrate`, `parse_sentence`, `resolve_context`, `optional_groq`.
- Produces: `async plan_night(req: NightRequest, mcp, ctx: dict, settings: dict, basket_cfg: dict, groq=None) -> PlanResult` — runs the four finders with `asyncio.gather(return_exceptions=True)` (skips dineout/food when `want_dinner/want_dessert` false), adds finder notes to `PlanResult.notes`, solves, narrates.
  CLI: `uv run python scripts/plan.py "<sentence>"` or `--area --date --party --budget [--vibe ...] [--dinner ...] [--dessert ...]`; when parsing fails it prints the problems and the equivalent flags to fill in, exits 2.

- [ ] **Step 1: Failing tests** (FakeMCP from Task 3 with all fixtures):
  - `test_plan_night_end_to_end_fixtures` → ≥ 1 plan, every `CostLine.sources` non-empty, `why` non-empty, `groq=None`.
  - `test_food_server_error_still_plans` → food fake raises → plans have `dessert is None`, a note mentions food (Review Focus 4).
  - `test_scenes_error_gives_no_events` → `no_plan.reason == "no_events"`.
- [ ] **Step 2–4:** run → FAIL, implement, run → PASS.
- [ ] **Step 5: Live smoke** — `GROQ_API_KEY=proxy-injected uv run python scripts/plan.py "Date night Saturday in Indiranagar, 2 people, ₹2500, stand-up comedy"` → prints plans or a typed no-plan reason, < 20 s; then the same with `GROQ_API_KEY` unset → asks for flags; then with flags → same plans.
- [ ] **Step 6: Commit** `git commit -m "Planner pipeline and CLI"`

### Task 9: Streamlit UI

**Files:** Modify `app/streamlit_app.py`; Test `tests/test_app.py` (Streamlit `AppTest`)

**Interfaces:**
- Consumes: `parse_sentence`, `validate_draft`, `plan_night`, `PlanResult`.
- Produces: page with sentence box; on problems a `st.form` pre-filled from the draft with problem fields marked; up to 3 cards: timeline (event, dinner, dessert, "Tomorrow 8 AM" basket), cost bar split by server with estimate marks, why line, "Powered by Swiggy / Dineout / Instamart" badge per section; `DEMO_MODE` banner; no order buttons.

- [ ] **Step 1: Failing tests** with `AppTest.from_file` and `plan_night`/`parse_sentence` monkeypatched: sentence success → 3 cards rendered (`"Powered by Dineout"` present); parse failure → form shown with area pre-filled.
- [ ] **Step 2–4:** run → FAIL, implement, run → PASS.
- [ ] **Step 5: Manual check** — `uv run streamlit run app/streamlit_app.py`, screenshot with Playwright at deviceScaleFactor 2 for the user.
- [ ] **Step 6: Commit** `git commit -m "Streamlit plan cards with form fallback"`

### Task 10: Optional Groq vibe ranking

**Files:** Modify `core/finders/scenes.py`; Test `tests/test_finders.py`

**Interfaces:**
- Consumes: `complete_json`, `LLMUnavailable`.
- Produces: `async rank_by_vibe(events: list[dict], vibe: list[str], client, models) -> dict[str, float]` — sends ≤ 20 `{eventId, eventName}`; accepts only returned IDs present in the input; scores 0..1. `find_events` calls it only when every candidate's `keyword_score` is 0 and a client exists.

- [ ] **Step 1: Failing tests** — invented ID ignored; LLM unavailable → keyword order kept; not called when a keyword hit exists.
- [ ] **Step 2–4:** run → FAIL, implement, run → PASS.
- [ ] **Step 5: Commit** `git commit -m "Optional Groq vibe ranking for Scenes"`

### Task 11: Live results and docs

**Files:** Create `scripts/run_planner_eval.py`, `docs/results.md`; Modify `README.md`, `docs/build_log.md`

- [ ] **Step 1:** `run_planner_eval.py` runs `plan_night` on the 10 `PROMPTS` from `scripts/baseline_single_agent.py` (via `parse_sentence`, form-free fallback: if parsing fails, record it), recording plans found, no-plan reasons, Swiggy calls, Groq requests, latency.
- [ ] **Step 2:** Run it live; write `docs/results.md`: planner table next to the agent numbers already measured (Groq baseline 413 on all 10; OpenRouter 3/10 ran, 0 finished; specialists 4/12).
- [ ] **Step 3:** README: new status, run instructions (CLI + Streamlit, Groq optional). Build log: "why we dropped agents" entry.
- [ ] **Step 4:** Grep check — `git grep -nE "sk-or-v1|gsk_|addressId\":\s*\"[0-9]"` returns nothing.
- [ ] **Step 5: Commit** `git commit -m "Planner results and docs"`
