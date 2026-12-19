# Plan My Night

One sentence in, 2–3 complete evening plans out. Built on the four Swiggy MCP servers
(Scenes → Dineout → Food → next-morning Instamart). Local, personal side project.

> Status: rule-based planner working end to end (CLI + Streamlit). No LLM required; Groq's free tier is
> optional for reading the sentence and writing the "why" lines. The earlier LLM-agent work and its
> measurements are kept in `core/agents/`, `scripts/baseline_single_agent.py` and `docs/results.md`.

## How it works

1. **Request:** one sentence, parsed by Groq into area/date/party/budget/interests and checked in code
   (`core/intent.py`, areas in `config/areas.yaml`). No Groq key, or an unclear sentence → a form.
2. **Finders** (`core/finders/`): fixed Swiggy read-tool sequences + rules. Scenes finds events on the date;
   Dineout searches around each chosen venue; Food finds a dessert from one restaurant; Instamart builds the
   breakfast basket (your usual brands first). Every price/time/slot comes from a tool result (`core/hydrate.py`).
3. **Solver** (`core/solver.py`): dinner ≥ 30 min before or ≥ 15 min after the event, ≤ 2 km from the venue,
   dessert when you get home, basket always included, total ≤ budget (dessert goes first, then dinner).
   The event is optional: if none fits the date or budget, or you turn it off (`--no-event`, the form's
   "An event" box), the plan is dinner near your area + dessert + breakfast, flagged "no event fits".
4. **Why-lines** (`core/narrator.py`): Groq, fact-checked against the plan; template otherwise.

## Setup

```bash
uv sync
cp .env.example .env                  # optional GROQ_API_KEY; DEMO_MODE=true by default
uv run python scripts/auth_login.py   # Swiggy login (phone + OTP); --start/--finish when headless
uv run pytest
```

Plan a night:

```bash
uv run python scripts/plan.py "Date night Saturday in Indiranagar, 2 people, ₹2500, stand-up comedy"
uv run python scripts/plan.py --area Indiranagar --date 2026-12-19 --party 2 --budget 2500 --vibe comedy
uv run streamlit run app/streamlit_app.py
```

Tokens live in your OS keyring (or `.secrets/tokens.json`, chmod 600, gitignored). They are never printed.

## Safety

- Specialists hold only read tools (`core/tool_registry.py`). Every write tool goes through `core/action_gate.py`.
- `DEMO_MODE=true` stops at the cart. UPI payment is behind `ENABLE_UPI=false`.
- Unknown or new tools are treated as writes (fail closed).

## Attribution

Powered by Swiggy · Powered by Instamart · Powered by Dineout. Each badge sits next to the service
it attributes, per the Swiggy Builders brand guidelines.
