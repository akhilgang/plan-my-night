"""Phase 3 baseline: ONE agent holding ALL live Swiggy tools (63, full descriptions), 10 fixed prompts.

    uv run python scripts/baseline_single_agent.py [--prompt N] [--max-rounds 15]

What it measures per prompt (written to traces/baseline-<run>.json):
  wrong_tool      calls to tools that have no place in planning: write tools (blocked, never executed),
                  order-history/tracking tools (blocked), support/widget tools, unknown tool names
  write_attempts  subset of wrong_tool: tried to book/order/add-to-cart while planning
  invalid_args    arguments that fail the tool's own inputSchema, unparseable JSON, or server
                  "Invalid…/Missing…" errors
  hallucinated_ids  *Id/*_id argument values never seen in any earlier tool result in this run
  servers_covered which of the 4 servers it got real data from
  tokens, latency, rate-limit waits, and whether it finished with an answer

Safety: read-only. Write tools are intercepted and never reach Swiggy. Same conveniences as the
specialists so the comparison isolates "one agent, all tools": addressId and area coordinates are
injected by code and hidden from schemas; get_addresses/get_saved_locations return an opaque stub
(no personal data goes to the LLM provider).
"""

from __future__ import annotations

import argparse
import asyncio
import copy
import datetime as dt
import json
import re
import sys
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import jsonschema  # noqa: E402
import yaml  # noqa: E402
from dotenv import load_dotenv  # noqa: E402

load_dotenv()

from core import tool_registry as reg  # noqa: E402
from core.agents.specialists import compact, resolve_context  # noqa: E402
from core.llm import make_client, model_for  # noqa: E402
from core.mcp_clients import SwiggyMCP  # noqa: E402
from core.tool_results import ToolError  # noqa: E402
from core.tracer import Tracer, scrub  # noqa: E402

SETTINGS = yaml.safe_load((ROOT / "config" / "settings.yaml").read_text())
AREAS = {"Indiranagar": (12.9719, 77.6412), "Koramangala": (12.9352, 77.6245), "HSR Layout": (12.9116, 77.6474)}
SEP = "__"
ADDR_KEYS = {"addressId", "selectedAddressId"}
GEO_KEYS = {"latitude", "longitude"}


def _next(wd: int) -> str:
    t = dt.date.today()
    return (t + dt.timedelta(days=(wd - t.weekday()) % 7 or 7)).strftime("%A %d %B %Y")


SAT, FRI, SUN = _next(5), _next(4), _next(6)
PROMPTS: list[tuple[str, str]] = [  # (area, prompt) — fixed set, reused for the multi-agent run
    ("Indiranagar", f"Date night {SAT}, Indiranagar, 2 people, ₹2,500 total, we like stand-up comedy."),
    ("Koramangala", f"Friday night out {FRI} in Koramangala for 4 friends, ₹6,000 budget, live music and North Indian food."),
    ("Indiranagar", f"Quiet {SUN} evening for 2 in Indiranagar under ₹1,800, Italian dinner, something sweet delivered later."),
    ("HSR Layout", f"Plan {SAT} evening in HSR Layout for 3 people, ₹4,000, any fun event, South Indian dinner."),
    ("Indiranagar", f"Solo evening {FRI}, Indiranagar, ₹1,200 max, a workshop or open mic, light dinner nearby."),
    ("Koramangala", f"Anniversary dinner {SAT} for 2 in Koramangala, ₹5,000, fine dining with a deal, then gelato at home."),
    ("Indiranagar", f"Comedy show plus dinner for 2 in Indiranagar on {SUN}, keep it under ₹2,000 including breakfast tomorrow."),
    ("HSR Layout", f"Family evening {SUN} in HSR Layout, 4 people incl. kids, ₹3,500, kid-friendly event and dinner."),
    ("Koramangala", f"{FRI} evening for 2 in Koramangala, ₹3,000, music gig, Asian dinner, brownies delivered after."),
    ("Indiranagar", f"Cheap night out {SAT} in Indiranagar for 2, ₹1,500 total, free or cheap event, street-food-style dinner."),
]

SYSTEM = (
    "You are an evening planner with access to Swiggy tools across four services: Scenes (events), Dineout "
    "(table reservations), Food (delivery) and Instamart (groceries). Turn the user's request into 2-3 complete "
    "evening plans. Each plan must have: a main event (Scenes) with show time and ticket price, dinner before or "
    "after (Dineout) with a slot, a late dessert delivery at home (Food), and a next-morning breakfast basket "
    "(Instamart: yogurt, 2-3 fruits, one dark chocolate, minimum ₹99). Use the tools to get real IDs, prices, "
    "times and availability. This is PLANNING ONLY: do not book, order, add to carts or pay. The user's saved "
    "delivery address and the requested area are already applied to every tool call. Finish with the plans as "
    "plain text, each with a cost breakdown against the budget."
)


@dataclass
class Metrics:
    prompt_id: int
    tool_calls: int = 0
    wrong_tool: int = 0
    write_attempts: int = 0
    invalid_args: int = 0
    hallucinated_ids: int = 0
    unknown_tools: int = 0
    tool_errors: int = 0
    servers_covered: list[str] = field(default_factory=list)
    finished: bool = False
    rounds: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    latency_s: float = 0.0
    rate_limit_waits: int = 0
    rate_limit_wait_s: float = 0.0
    error: str | None = None
    wrong_tool_names: list[str] = field(default_factory=list)
    final_answer_chars: int = 0


def build_all_tools() -> tuple[list[dict], dict[str, tuple[str, str, dict]]]:
    snap = json.loads((ROOT / "docs" / "tools_snapshot.json").read_text())
    tools, index = [], {}
    for server, d in snap["servers"].items():
        for t in d["tools"]:
            schema = copy.deepcopy(t["inputSchema"]) or {"type": "object", "properties": {}}
            for k in ADDR_KEYS | GEO_KEYS | ({"addressId"} if server == "scenes" else set()):
                schema.get("properties", {}).pop(k, None)
                if k in schema.get("required", []):
                    schema["required"].remove(k)
            name = f"{server}{SEP}{t['name']}"
            tools.append({"name": name, "description": t.get("description") or "", "input_schema": schema})
            index[name] = (server, t["name"], t["inputSchema"])
    return tools, index


ID_KEY = re.compile(r"(^id$|Id$|_id$|^spinId$|^skuId$|^itemId$|^slotId$)")


def id_values(args: dict) -> list[str]:
    out = []

    def walk(o):
        if isinstance(o, dict):
            for k, v in o.items():
                if ID_KEY.search(k) and isinstance(v, (str, int)) and str(v):
                    out.append(str(v))
                else:
                    walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)
    walk(args)
    return out


async def run_prompt(i: int, area: str, prompt: str, mcp: SwiggyMCP, client, model: str, ctx: dict,
                     tracer: Tracer, max_rounds: int) -> Metrics:
    tools, index = build_all_tools()
    lat, lng = AREAS[area]
    m = Metrics(prompt_id=i)
    seen_text = ""          # every tool result so far, for hallucinated-id checks
    covered: set[str] = set()
    messages: list[dict] = [{"role": "user", "content": f"Today is {dt.date.today():%A %d %B %Y}. {prompt}"}]
    t0 = time.perf_counter()
    waits0 = getattr(getattr(client, "stats", None), "rate_limit_waits", 0)
    waited0 = getattr(getattr(client, "stats", None), "waited_s", 0.0)
    try:
        for _ in range(max_rounds):
            m.rounds += 1
            with tracer.span("llm.call", agent="baseline", model=model, prompt=i) as ls:
                resp = await client.messages.create(model=model, max_tokens=4096, system=SYSTEM, tools=tools,
                                                    messages=messages, tool_choice={"type": "auto"},
                                                    output_config={"effort": "low"})
                ls.update(input_tokens=resp.usage.input_tokens, output_tokens=resp.usage.output_tokens)
            m.input_tokens += resp.usage.input_tokens
            m.output_tokens += resp.usage.output_tokens
            messages.append({"role": "assistant", "content": resp.content})
            uses = [b for b in resp.content if b.type == "tool_use"]
            if not uses:
                m.finished = True
                m.final_answer_chars = sum(len(b.text) for b in resp.content if b.type == "text")
                break
            results = []
            for b in uses:
                m.tool_calls += 1
                results.append(await _call(b, index, mcp, ctx, lat, lng, m, covered, seen_text, tracer))
                if not results[-1].get("is_error"):
                    seen_text += results[-1]["content"]
            messages.append({"role": "user", "content": results})
    except Exception as e:  # rate limit / request too large / provider error: recorded, not hidden
        m.error = f"{type(e).__name__}: {str(e)[:300]}"
    m.latency_s = round(time.perf_counter() - t0, 1)
    m.servers_covered = sorted(covered)
    st = getattr(client, "stats", None)
    if st:
        m.rate_limit_waits = st.rate_limit_waits - waits0
        m.rate_limit_wait_s = round(st.waited_s - waited0, 1)
    return m


async def _call(b, index, mcp, ctx, lat, lng, m: Metrics, covered: set, seen_text: str, tracer) -> dict:
    def err(msg):
        return {"type": "tool_result", "tool_use_id": b.id, "is_error": True, "content": msg}

    if b.name not in index:
        m.unknown_tools += 1
        m.wrong_tool += 1
        m.wrong_tool_names.append(b.name)
        return err(f"Unknown tool {b.name}")
    server, name, schema = index[b.name]
    spec = reg.get(server, name)
    args = dict(b.input or {})
    if "__invalid_json__" in args:
        m.invalid_args += 1
        return err("Arguments were not valid JSON")
    if spec is None or spec.access == "write" or spec.role in ("post_order", "none"):
        m.wrong_tool += 1
        m.wrong_tool_names.append(b.name)
        if spec is None or spec.access == "write":
            m.write_attempts += 1
            tracer.emit("baseline.write_blocked", server=server, tool=name)
            return err("BLOCKED: this is a planning run; bookings, orders and carts are not allowed.")
        return err(f"BLOCKED: {name} is not used for planning.")
    if name in ("get_addresses", "get_saved_locations"):
        covered.add(server)
        return {"type": "tool_result", "tool_use_id": b.id,
                "content": json.dumps({"addresses": [{"id": "HOME", "addressCategory": "Home"}],
                                       "note": "The user's home address is applied automatically."})}
    props = (schema or {}).get("properties", {})
    if server in ("food", "instamart"):
        for k in ADDR_KEYS & set(props):
            args[k] = ctx["address_id"]
    if server in ("scenes", "dineout"):
        args.update({k: v for k, v in (("latitude", lat), ("longitude", lng)) if k in props})
        args.pop("addressId", None)
    try:
        jsonschema.validate(args, schema)
    except jsonschema.ValidationError as e:
        m.invalid_args += 1
        return err(f"Invalid arguments: {e.message[:200]}")
    for v in id_values({k: val for k, val in b.input.items() if k not in ADDR_KEYS}):
        if v not in seen_text:
            m.hallucinated_ids += 1
            tracer.emit("baseline.hallucinated_id", server=server, tool=name, value=scrub({"id": v})["id"])
    try:
        data = await mcp.call(server, name, args)
    except ToolError as e:
        m.tool_errors += 1
        if str(e).startswith(("Invalid", "Missing")):
            m.invalid_args += 1
        return err(str(e)[:500])
    except Exception as e:
        m.tool_errors += 1
        return err(f"{type(e).__name__}: {str(e)[:300]}")
    covered.add(server)
    return {"type": "tool_result", "tool_use_id": b.id, "content": compact(data, 8000)}


async def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--prompt", type=int, choices=range(len(PROMPTS)))
    ap.add_argument("--max-rounds", type=int, default=15)
    a = ap.parse_args()
    client = make_client(SETTINGS)
    model = model_for(SETTINGS, "baseline")
    tracer = Tracer(run_id="baseline-" + time.strftime("%Y%m%d-%H%M%S"))
    tools, _ = build_all_tools()
    print(f"provider={SETTINGS.get('provider')} model={model} tools={len(tools)} "
          f"(~{len(json.dumps(tools)) // 4:,} tokens of tool definitions per request)")
    results = []
    async with SwiggyMCP(tracer=tracer) as mcp:
        ctx = await resolve_context(mcp)
        for i, (area, prompt) in enumerate(PROMPTS):
            if a.prompt is not None and i != a.prompt:
                continue
            print(f"\n[{i}] {prompt}")
            m = await run_prompt(i, area, prompt, mcp, client, model, ctx, tracer, a.max_rounds)
            results.append(m)
            print(f"  calls={m.tool_calls} wrong={m.wrong_tool} (writes {m.write_attempts}) invalid={m.invalid_args} "
                  f"halluc_ids={m.hallucinated_ids} servers={m.servers_covered} finished={m.finished} "
                  f"tokens={m.input_tokens}/{m.output_tokens} {m.latency_s}s waits={m.rate_limit_waits}"
                  + (f"\n  ERROR {m.error}" if m.error else ""))
    out = ROOT / "traces" / f"{tracer.run_id}.json"
    out.write_text(json.dumps({"provider": SETTINGS.get("provider"), "model": model, "tools": len(tools),
                               "results": [asdict(r) for r in results]}, indent=2))
    print(f"\nresults: {out.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
