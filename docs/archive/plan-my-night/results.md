# Results

Ten fixed prompts (`scripts/baseline_single_agent.py: PROMPTS`) covering Indiranagar, Koramangala and HSR Layout, 1–4 people, ₹1,200–₹6,000. Everything was run read-only against live Swiggy MCP.

## LLM agents (measured, then dropped)

### One agent, all 63 tools

| Run | Provider / model | Prompts with ≥1 tool call | Finished a plan | Tool calls | Invalid args | Hallucinated IDs | Input tokens |
|---|---|---|---|---|---|---|---|
| `baseline-20261217-194756` | Groq free · gpt-oss-120b | 0 / 10 (HTTP 413 on every first request) | 0 / 10 | 0 | 0 | 0 | 0 |
| `baseline-20261218-113503` | OpenRouter free · Nemotron 3 Ultra | 3 / 10 | 0 / 10 | 15 · 15 · 9 | 0 · 5 · 0 | 0 | 560k · 624k · 338k |

- **Groq:** the 63 tool definitions alone are about 26k tokens. The free tier allows 8k tokens per minute.
- **OpenRouter:**
  - Prompts 0 and 1 used up the 15-round cap.
  - Prompt 2 hit the key's 50 requests/day limit at round 10.
  - Prompts 3–9 never ran.
  - About 1.5M input tokens went in, and no plan came out.

### Specialists (one small agent per server, Groq free)

| Server | Passed | Why it failed |
|---|---|---|
| Scenes | 3 / 3 | — |
| Food | 1 / 3 | `search_menu` schema's `anyOf` still requires the address/coordinates hidden from the model → Groq `400 tool_use_failed` |
| Dineout | 0 / 3 | model sent `sortKey: null` → Groq validates arguments server-side, `400 tool_use_failed` |
| Instamart | 0 / 3 | ~11k-token requests, over the 8k tokens/minute cap → 413 |
| **Total** | **4 / 12** | |

## Rule-based planner

### Live happy flow (19 Dec, 00:02 UTC)

`scripts/plan.py "Date night Sunday in Indiranagar, 2 people, ₹3000 total, we like stand-up comedy"`, with Groq parsing the sentence and writing the why-line:

```
Indiranagar · Sun 20 Dec · 2 people · ₹3,000 · stand-up comedy

━━ Plan 1: Middle Room ━━  ₹2,281 of ₹3,000 (₹719 left)
     Sun 7:00 PM  event     Middle Room  [scenes]
     Sun 9:50 PM  dessert   Food@149  [food]
     Mon 8:00 AM  breakfast Breakfast basket  [instamart]
   ₹ 1,780  Standing Pass × 2
   ₹   225~ Dessert from Food@149 (before fees)
   ₹   276  Breakfast basket
   ⚑ dinner dropped to fit budget
(16.0s)
```

- **Done end to end in 16 s.** All four servers were used, and every price came from a Swiggy tool result.
- **Dinner was dropped:** tickets took ₹1,780 of the ₹3,000, and no table near the venue fit the remaining ₹1,220.
- **Dineout returned no payload from `get_available_slots`** for some restaurants. Those restaurants are skipped and reported in the notes, not shown.

### 10-prompt eval (19 Dec, 06:12 UTC)

`scripts/run_planner_eval.py --pause 60`. Every prompt ran; Swiggy didn't rate-limit this time. Trace: `traces/planner-eval-20261219-061221.json`.

| # | Prompt (short) | Plans | Top plan | ₹ total / budget | Flags | Swiggy calls | Groq | Time |
|---|---|---|---|---|---|---|---|---|
| 0 | Date night, Indiranagar, 2, ₹2,500, comedy | 1 | Middle Room | 2,195 / 2,500 | dinner dropped to fit budget | 16 | 3 | 10.4 s |
| 1 | Friday, Koramangala, 4, ₹6,000, music + North Indian | 1 | Middle Room | 4,340 / 6,000 | no table fits | 10 | 3 | 4.9 s |
| 2 | Quiet Sunday, Indiranagar, 2, ₹1,800, Italian | 0 | over budget | – | – | 22 | 2 | 8.1 s |
| 3 | Saturday, HSR, 3, ₹4,000, any event, South Indian | 1 | Middle Room | 3,372 / 4,000 | dinner dropped to fit budget | 16 | 3 | 8.8 s |
| 4 | Solo, Indiranagar, ₹1,200, workshop/open mic | 1 | Middle Room | 1,073 / 1,200 | no table fits, dessert dropped | 10 | 3 | 4.3 s |
| 5 | Anniversary, Koramangala, 2, ₹5,000, fine dining | 1 | Middle Room | 2,326 / 5,000 | dinner dropped to fit budget | 16 | 3 | 10.1 s |
| 6 | Comedy + dinner, Indiranagar, 2, ₹2,000 incl. breakfast | 0 | over budget | – | – | 24 | 1 | 7.7 s |
| 7 | Family, HSR, 4 incl. kids, ₹3,500 | 0 | over budget | – | – | 24 | 1 | 2.8 s |
| 8 | Friday, Koramangala, 2, ₹3,000, gig + Asian | 1 | Middle Room | 2,135 / 3,000 | no table fits | 10 | 3 | 6.9 s |
| 9 | Cheap night, Indiranagar, 2, ₹1,500 | 0 | over budget | – | – | 16 | 1 | 4.7 s |

**Summary:**
- 10/10 sentences parsed.
- 6/10 got a plan, and none included dinner.
- 4/10 came back over budget.
- Median 7.3 s, 10–24 Swiggy calls and ≤ 3 Groq requests per prompt.
- No invented numbers: every price is copied from a tool result.

**Why every plan is Middle Room.** `discover_events`, called with only a location, returns just 8 featured events for the next two weeks (1–2 per date) plus `collectionChips`. The finder never asks for more, so most dates have a single candidate:
- one ₹890 standing pass;
- if that alone doesn't fit the budget, the prompt comes back over budget.

Scenes also has `get_events_collection(collectionIdentifier)` for genre chips (Comedy, Music, …). Using the chips that match the request's interests is the fix. It isn't done yet.

**Why there's no dinner.** Middle Room is about 5 km from Indiranagar and Koramangala. Near it:
- some tables only fit before the show;
- some failed the 2 km rule;
- the rest cost more than the budget left after tickets.

The "no machine-readable payload" notes come from `get_available_slots` replies that are prose only. A direct call shows a restaurant *with* slots returns them in `_meta` as before, so those notes look like restaurants with no slots. They are skipped, which is correct.

### Rate limits

Swiggy's gateway rate-limits a single account with no `Retry-After` header:
- It returned 429 from about 19:00 to 00:00 UTC on 18 Dec, after a day of debugging.
- About 30 calls set it off again at 00:02.
- By 06:00 the 10-prompt run (164 calls, one session, 60 s pauses) went through.

The eval script now stops at the first rate-limited prompt instead of continuing.

### What was verified so far

- **Two live CLI runs before the rate limit.** Each took 14 s and returned one plan with an event, dessert and basket. They had "no table fits" because the venue was 5.4 km from the area, which led to the venue-locality Dineout fix.
- **Live Groq sentence parsing:** area, date, party, budget, vibe and dinner preferences all came out correctly.
- **Offline sample night** (recorded Swiggy data): full pipeline, rendered in the UI.
- **146 tests**, solver at 100% line coverage. They cover finders, solver, narrator fact-check, the planner with a failing server, and the UI via Streamlit AppTest.
