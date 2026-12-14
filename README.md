# Plan My Night

One sentence in, 2–3 complete evening plans out. Built on the four Swiggy MCP servers
(Scenes → Dineout → Food → next-morning Instamart). Local, personal side project.

> Status: Phase 0 (scaffold) + Phase 1 (connect) done — 63 live tools, see `docs/tools_snapshot.json` and `docs/build_log.md`.

## Setup

```bash
uv sync
cp .env.example .env              # add ANTHROPIC_API_KEY; DEMO_MODE=true by default
uv run python scripts/auth_login.py   # browser login (phone + OTP)
uv run python scripts/list_tools.py   # live tool list -> docs/tools_snapshot.json
uv run pytest
```

Tokens live in your OS keyring (or `.secrets/tokens.json`, chmod 600, gitignored). They are never printed.

## Safety

- Specialists hold only read tools (`core/tool_registry.py`). Every write tool goes through `core/action_gate.py`.
- `DEMO_MODE=true` stops at the cart. UPI payment is behind `ENABLE_UPI=false`.
- Unknown or new tools are treated as writes (fail closed).

## Attribution

Powered by Swiggy · Powered by Instamart · Powered by Dineout. Each badge sits next to the service
it attributes, per the Swiggy Builders brand guidelines.
