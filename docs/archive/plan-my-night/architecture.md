# Architecture

Plan My Night turns one sentence into up to three complete evening plans: an event, dinner near the venue,
dessert at home and tomorrow's breakfast. Everything on the main path is deterministic code; an LLM is optional.

## Request to plans

```mermaid
flowchart TB
    U["Sentence or form<br/>(Streamlit / CLI)"] --> I
    subgraph INTENT["1 · Request"]
        I["Groq JSON parse<br/><i>optional</i>"] --> V["validate_draft<br/>areas.yaml, date ≤ 14 days,<br/>party 1-10, budget > 0"]
        F["Form<br/><i>no key / unclear sentence</i>"] --> V
    end
    V --> R["NightRequest"]

    subgraph FINDERS["2 · Rule-based finders: fixed Swiggy read calls, rules pick IDs"]
        S["Scenes<br/>discover_events → list_event_shows<br/>on the date, in the window, tickets ≥ party"]
        D["Dineout (after Scenes)<br/>search by venue locality at venue coords<br/>→ details + available slots"]
        FD["Food<br/>search_menu per dessert pref<br/>one restaurant per cart"]
        IM["Instamart<br/>your_go_to_items → search_products<br/>yogurt · fruits · dark chocolate"]
        S -- "top 2 venues" --> D
    end
    R --> S & FD & IM

    subgraph TRUST["Evidence + hydration"]
        H["core/hydrate.py<br/>every price, time, slot, ETA<br/>copied from recorded tool results;<br/>unknown IDs rejected"]
    end
    S & D & FD & IM --> H

    H --> SOLV["3 · Solver (pure code)<br/>dinner ≥30 min before / ≥15 min after<br/>≤ 2 km from venue · total ≤ budget<br/>drop dessert, then dinner, never breakfast<br/>no event fits → dinner near the area instead<br/>rank: complete → travel band → vibe → money left"]
    SOLV --> N["4 · Why-lines<br/>Groq, rejected if it adds a number<br/>not in the plan → template"]
    N --> OUT["Up to 3 plan cards<br/>timeline · budget bar · basket<br/>Powered by Swiggy / Dineout / Instamart"]

    G[("Groq free tier<br/>≤ 3 requests per plan<br/>never required")] -.-> I
    G -.-> N
    G -. "only if no event name<br/>matches the interests" .-> S
    SW[("Swiggy MCP<br/>4 servers, read tools only<br/>≤ 4 calls in flight")] --- S & D & FD & IM
```

## Guarantees and where they live

| Guarantee | Where |
|---|---|
| Read-only: finders can't reach write tools | `core/mcp_clients.py` `ScopedClient`, `core/tool_registry.py` |
| Every number on a card comes from a Swiggy result | `core/hydrate.py`, `core/evidence.py` |
| The address id never leaves code | `core/finders/base.py` `Caller` injects it |
| Works with no LLM key | `core/intent.py` form fallback, `core/narrator.py` template |
| LLM text can't invent numbers | `core/narrator.py` `numbers_ok` |
| Gentle on Swiggy's gateway | `core/planner.py` `Throttled` (4 in flight), one session, address resolved once |
| One slow server can't sink a plan | `core/finders/base.py` `Caller` and `core/planner.py` `_safe` catch errors; that part is left out and noted |

**Slow servers.** A Swiggy read call that hangs waits `swiggy.request_timeout_s` (30 s) and is retried up to
5 times with backoff, holding one of the 4 throttle slots meanwhile. So a server that hangs outright can add
about 3 minutes before the plan comes back without that part. A server that errors fails fast. Groq calls are
capped at 15 s per model.

## What it replaced

The first design (still in `core/agents/`) gave each Swiggy server an LLM specialist that called tools and
submitted IDs, plus a single-agent baseline holding all 63 tools. On free LLM tiers neither held up
(`docs/results.md`), so the specialists' tool-calling loops became the rule-based finders above. The
typed handoffs (Selection models) and the hydration layer stayed exactly the same.
