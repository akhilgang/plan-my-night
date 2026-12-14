"""One specialist per Swiggy server: a small Claude tool loop over that server's READ tools only.

Design (see docs/build_log.md):
- The LLM sees only its server's discovery tools (ScopedClient enforces it at call time too).
- Location/identity arguments are injected by code and hidden from the tool schemas:
  addressId for Food/Instamart (the user's real address id never enters the prompt),
  latitude/longitude of the requested area for Scenes/Dineout.
- The LLM finishes by calling `submit_selection` with IDs only. Deterministic hydrators then copy
  every price, time and ETA from the recorded tool results (core/hydrate.py). Unknown IDs are rejected.
"""

from __future__ import annotations

import asyncio
import copy
import json
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

import yaml
from pydantic import BaseModel, ValidationError

from core import hydrate
from core.evidence import Evidence
from core.mcp_clients import ScopedClient, SwiggyMCP, ToolNotAllowed
from core.schemas import (
    BasketSelection,
    DeliverySelection,
    EventSelection,
    NightRequest,
    SpecialistResult,
    TableSelection,
)
from core.tool_results import ToolError
from core.tracer import NULL_TRACER, Tracer, scrub

ROOT = Path(__file__).resolve().parents[2]
SUBMIT = "submit_selection"
MAX_ROUNDS = 8
HIDDEN_TOOLS = {"get_addresses", "get_saved_locations"}  # resolved once in code, not by the LLM
DROP_KEYS = {"imageUrl", "mastheadImageUrls", "menuImages", "menuImageGroups", "terms", "tnc", "offerLogo",
             "amenities", "badges", "upiIntentUrl", "bridgeUrl", "locationMapUrl", "phoneNumber"}


# ----------------------------------------------------------------------------- per-server config


@dataclass(frozen=True)
class Spec:
    server: str
    selection: type[BaseModel]
    system: str
    inject: Callable[[dict, NightRequest, dict], dict]   # (tool schema props, request, ctx) -> injected args


def _inject_address(props: dict, req: NightRequest, ctx: dict) -> dict:
    out = {}
    for k in ("addressId", "selectedAddressId"):
        if k in props and ctx.get("address_id"):
            out[k] = ctx["address_id"]
    return out


def _inject_area(props: dict, req: NightRequest, ctx: dict) -> dict:
    out = {}
    if "latitude" in props:
        out["latitude"] = req.area_lat
    if "longitude" in props:
        out["longitude"] = req.area_lng
    return out


_COMMON = (
    "You are a read-only research specialist inside an evening planner. You can only look things up; "
    "you cannot book, order or add to carts. Use the tools to find real options, then call "
    f"`{SUBMIT}` exactly once with IDs copied exactly from tool results. Never invent IDs. "
    "Do not state prices, times or ETAs anywhere: code reads those from the tool results. "
    "Be efficient: a few targeted calls, then submit. If nothing fits, submit an empty list and explain in notes."
)

SPECS: dict[str, Spec] = {
    "scenes": Spec(
        "scenes", EventSelection,
        _COMMON + "\n\nYou find the main EVENT for the evening on Swiggy Scenes. Use discover_events or "
        "get_events_collection for genre/vibe queries, search_events only for a named artist/show. For each "
        "promising event call list_event_shows to get show ids, ticket ids, times and availability. Pick up to "
        "3 events (show + ticket) on the requested date, starting inside the time window, on sale, with "
        "inventory, near the area, matching the vibe. Prefer a general-admission ticket for one person "
        "(code multiplies by party size); avoid group/kids passes unless asked.",
        _inject_area),
    "dineout": Spec(
        "dineout", TableSelection,
        _COMMON + "\n\nYou find DINNER table options on Swiggy Dineout. Search with search_restaurants_dineout "
        "(the area or a cuisine as query), then call get_restaurant_details and get_available_slots (date = the "
        "requested date) for each candidate. Pick up to 4 restaurants that have evening slots on that date, "
        "fit the cuisine preferences, are close to the area and have a cost for two that suits the budget. "
        "Code reads slot times and deals from get_available_slots, so you must call it for every pick.",
        _inject_area),
    "food": Spec(
        "food", DeliverySelection,
        _COMMON + "\n\nYou find a late-night DESSERT delivery on Swiggy Food. Use search_menu (e.g. the dessert "
        "preference, 'brownie', 'gelato') and/or search_restaurants + get_restaurant_menu. Pick up to 3 "
        "restaurants, each with 1-2 in-stock dessert items from that SAME restaurant (a Food cart holds one "
        "restaurant). Prefer open restaurants with short delivery times and modest prices.",
        _inject_address),
    "instamart": Spec(
        "instamart", BasketSelection,
        _COMMON + "\n\nYou build a next-morning BREAKFAST basket on Swiggy Instamart with exactly three "
        "categories: yogurt (plain or Greek, per the config), 2-3 different fresh fruits, and one dark "
        "chocolate (prefer >= the configured cocoa %). Call your_go_to_items FIRST and prefer brands the user "
        "already buys, then search_products for anything missing. For each category give the best in-stock "
        "variation's spinId as chosen and a second in-stock option as alternate. If a category has nothing "
        "suitable in stock, leave chosen null and say so in notes - never substitute an unrelated product. "
        "Quantities are set by code.",
        _inject_address),
}


# ----------------------------------------------------------------------------- tool definitions


def _snapshot_tools() -> dict[str, dict[str, dict]]:
    snap = json.loads((ROOT / "docs" / "tools_snapshot.json").read_text())
    return {s: {t["name"]: t for t in d["tools"]} for s, d in snap["servers"].items()}


def build_tools(spec: Spec, scoped: ScopedClient, injected_keys: set[str]) -> list[dict]:
    """Anthropic tool defs from the live snapshot, with injected args removed from the schema."""
    live = _snapshot_tools()[spec.server]
    tools = []
    for name in sorted(scoped.allowed - HIDDEN_TOOLS):
        t = live[name]
        schema = copy.deepcopy(t["inputSchema"]) or {"type": "object", "properties": {}}
        for k in injected_keys:
            schema.get("properties", {}).pop(k, None)
            if k in schema.get("required", []):
                schema["required"].remove(k)
        tools.append({"name": name, "description": (t.get("description") or "")[:1500], "input_schema": schema})
    sel_schema = spec.selection.model_json_schema()
    tools.append({"name": SUBMIT, "description": "Submit your final picks (IDs only). Call exactly once, last.",
                  "input_schema": sel_schema, "cache_control": {"type": "ephemeral"}})
    return tools


def compact(data: Any, limit: int = 12000) -> str:
    """Shrink a tool result for the LLM: drop media/legal text, cap lists and strings."""
    def walk(o, depth=0):
        if isinstance(o, dict):
            return {k: walk(v, depth + 1) for k, v in o.items() if k not in DROP_KEYS}
        if isinstance(o, list):
            return [walk(v, depth + 1) for v in o[:15]]
        if isinstance(o, str) and len(o) > 300:
            return o[:300] + "…"
        return o
    s = json.dumps(walk(data), ensure_ascii=False, separators=(",", ":"))
    return s if len(s) <= limit else s[:limit] + "…(truncated)"


def request_brief(spec: Spec, req: NightRequest, cfg: dict) -> str:
    base = {"date": req.date.isoformat(), "area": req.area, "party_size": req.party_size,
            "budget_inr_total_for_evening": req.budget_inr,
            "time_window": [req.time_window.start.isoformat("minutes"), req.time_window.end.isoformat("minutes")]}
    extra = {
        "scenes": {"vibe": req.vibe},
        "dineout": {"cuisine_prefs": req.dinner_prefs, "vibe": req.vibe},
        "food": {"dessert_prefs": req.dessert_prefs or ["dessert"]},
        "instamart": {"basket_config": cfg.get("categories", {}), "for": "tomorrow morning"},
    }[spec.server]
    return json.dumps({**base, **extra}, ensure_ascii=False)


# ----------------------------------------------------------------------------- the loop


@dataclass
class RunStats:
    tool_calls: int = 0
    tool_errors: int = 0
    invalid_args: int = 0
    disallowed: int = 0
    submit_retries: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read: int = 0


async def run_specialist(server: str, req: NightRequest, mcp: SwiggyMCP, client: Any, *, model: str,
                         ctx: dict | None = None, basket_cfg: dict | None = None,
                         tracer: Tracer = NULL_TRACER, effort: str = "low") -> SpecialistResult:
    spec = SPECS[server]
    ctx = ctx or {}
    basket_cfg = basket_cfg or yaml.safe_load((ROOT / "config" / "morning_basket.yaml").read_text())
    scoped = ScopedClient(mcp, server)
    live = _snapshot_tools()[server]
    injected_keys = {"addressId", "selectedAddressId"} if spec.inject is _inject_address else {"latitude", "longitude"}
    if server == "scenes":
        injected_keys |= {"addressId"}
    tools = build_tools(spec, scoped, injected_keys)
    evidence = Evidence(server)
    stats = RunStats()
    t0 = time.perf_counter()
    messages: list[dict] = [{"role": "user", "content": request_brief(spec, req, basket_cfg)}]
    selection: BaseModel | None = None

    with tracer.span("agent.specialist", server=server, model=model) as span:
        for _round in range(MAX_ROUNDS):
            with tracer.span("llm.call", server=server, model=model) as ls:
                resp = await client.messages.create(
                    model=model, max_tokens=8000, system=spec.system, tools=tools, messages=messages,
                    tool_choice={"type": "auto"}, output_config={"effort": effort},
                )
                u = resp.usage
                ls.update(input_tokens=u.input_tokens, output_tokens=u.output_tokens,
                          cache_read=getattr(u, "cache_read_input_tokens", 0) or 0, stop=resp.stop_reason)
            stats.input_tokens += u.input_tokens
            stats.output_tokens += u.output_tokens
            stats.cache_read += getattr(u, "cache_read_input_tokens", 0) or 0
            messages.append({"role": "assistant", "content": resp.content})   # keep thinking blocks intact

            uses = [b for b in resp.content if getattr(b, "type", None) == "tool_use"]
            if not uses:
                if resp.stop_reason == "refusal":
                    break
                stats.submit_retries += 1
                messages.append({"role": "user", "content": f"Please call `{SUBMIT}` now with your picks."})
                continue

            results = await asyncio.gather(*(_exec(b, spec, scoped, live, req, ctx, evidence, stats, tracer)
                                             for b in uses if b.name != SUBMIT))
            submit = next((b for b in uses if b.name == SUBMIT), None)
            blocks = list(results)
            if submit is not None:
                try:
                    selection = spec.selection.model_validate(submit.input)
                    blocks.append({"type": "tool_result", "tool_use_id": submit.id, "content": "Received."})
                except ValidationError as e:
                    stats.submit_retries += 1
                    blocks.append({"type": "tool_result", "tool_use_id": submit.id, "is_error": True,
                                   "content": f"Invalid selection: {e.errors()[:3]}"})
            messages.append({"role": "user", "content": blocks})
            if selection is not None:
                break

        options, rejected, notes = _hydrate(server, selection, evidence, req, basket_cfg)
        span.update(tool_calls=stats.tool_calls, tool_errors=stats.tool_errors, invalid_args=stats.invalid_args,
                    disallowed=stats.disallowed, rejected=len(rejected), options=len(options),
                    input_tokens=stats.input_tokens, output_tokens=stats.output_tokens, cache_read=stats.cache_read)

    return SpecialistResult(
        server=server, options=options, rejected=rejected, notes=notes,
        tool_calls=stats.tool_calls, input_tokens=stats.input_tokens, output_tokens=stats.output_tokens,
        latency_ms=round((time.perf_counter() - t0) * 1000, 1),
    )


async def _exec(block, spec: Spec, scoped: ScopedClient, live: dict, req: NightRequest, ctx: dict,
                evidence: Evidence, stats: RunStats, tracer: Tracer) -> dict:
    stats.tool_calls += 1
    name, args = block.name, dict(block.input or {})
    props = ((live.get(name) or {}).get("inputSchema") or {}).get("properties", {})
    args.update(spec.inject(props, req, ctx))
    if spec.server == "scenes" and "addressId" in props:
        args.pop("addressId", None)   # Scenes works from area coordinates, not the home address
    try:
        data = await scoped.call(name, args)
    except ToolNotAllowed as e:
        stats.disallowed += 1
        return {"type": "tool_result", "tool_use_id": block.id, "is_error": True, "content": str(e)}
    except ToolError as e:
        stats.tool_errors += 1
        msg = str(e)
        if msg.startswith(("Invalid", "Missing")):
            stats.invalid_args += 1
        tracer.emit("tool.error", server=spec.server, tool=name, args=scrub(args), error=msg[:200])
        return {"type": "tool_result", "tool_use_id": block.id, "is_error": True, "content": msg[:500]}
    except Exception as e:  # transport / MCP protocol errors
        stats.tool_errors += 1
        return {"type": "tool_result", "tool_use_id": block.id, "is_error": True,
                "content": f"{type(e).__name__}: {str(e)[:300]}"}
    evidence.add(name, args, data)
    return {"type": "tool_result", "tool_use_id": block.id, "content": compact(data)}


def _hydrate(server, selection, evidence, req, cfg):
    if selection is None:
        empty = {"scenes": EventSelection(), "dineout": TableSelection(), "food": DeliverySelection()}.get(server)
        if empty is None:
            return [], [], "specialist did not submit a selection"
        selection = empty
    notes = getattr(selection, "notes", "")
    if server == "scenes":
        opts, rej = hydrate.hydrate_events(selection, evidence, req)
    elif server == "dineout":
        opts, rej = hydrate.hydrate_tables(selection, evidence, req)
    elif server == "food":
        opts, rej = hydrate.hydrate_delivery(selection, evidence, req)
    else:
        basket, rej = hydrate.hydrate_basket(selection, evidence, req, cfg)
        opts = [basket]
    return opts, rej, notes


# ----------------------------------------------------------------------------- shared context


async def resolve_context(mcp: SwiggyMCP) -> dict:
    """One get_addresses per session (rate-limits doc). Uses Swiggy's own default resolution."""
    data = await mcp.call("food", "get_addresses", {})
    res = data.get("resolution") or {}
    aid = res.get("defaultAddressId") or next((a["id"] for a in data.get("addresses") or []), None)
    return {"address_id": aid, "needs_address_clarification": bool(res.get("needsUserClarification"))}
