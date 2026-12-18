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

⟨Live run pending. Swiggy's gateway returned 429 on every request, including the session handshake, from about 19:00 UTC on 18 Dec, after a day of debugging runs. `scripts/run_planner_eval.py --pause 15` fills this table.⟩

| Prompt | Plans | Top plan | Total / budget | Swiggy calls | Groq requests | Latency |
|---|---|---|---|---|---|---|

### What was verified so far

- **Two live CLI runs before the rate limit.** Each took 14 s and returned one plan with an event, dessert and basket. They had "no table fits" because the venue was 5.4 km from the area, which led to the venue-locality Dineout fix.
- **Live Groq sentence parsing:** area, date, party, budget, vibe and dinner preferences all came out correctly.
- **Offline sample night** (recorded Swiggy data): full pipeline, rendered in the UI.
- **146 tests**, solver at 100% line coverage. They cover finders, solver, narrator fact-check, the planner with a failing server, and the UI via Streamlit AppTest.
