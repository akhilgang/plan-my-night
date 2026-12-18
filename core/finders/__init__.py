"""Rule-based finders: fixed Swiggy read calls + rules -> the same Selection models the LLM specialists
submitted, hydrated by core/hydrate.py so every number comes from a tool result."""

from __future__ import annotations

import time

from core.agents.specialists import _hydrate
from core.finders.base import Caller
from core.schemas import NightRequest, SpecialistResult


async def run_finder(server: str, req: NightRequest, mcp, ctx: dict, cfg: dict, groq=None,
                     models: list[str] = ()) -> SpecialistResult:
    from core.finders import dineout, food, instamart, scenes
    finders = {"scenes": scenes.find_events, "dineout": dineout.find_tables,
               "food": food.find_delivery, "instamart": instamart.find_basket}
    t0 = time.perf_counter()
    caller = Caller(mcp, server, req, ctx)
    if server == "scenes":   # the only finder with an optional LLM step (vibe ranking)
        selection = await scenes.find_events(req, caller, cfg, groq=groq, models=models)
    else:
        selection = await finders[server](req, caller, cfg)
    options, rejected, notes = _hydrate(server, selection, caller.evidence, req, cfg)
    notes = "; ".join(x for x in [notes, *caller.errors] if x)
    return SpecialistResult(server=server, options=options, rejected=rejected, notes=notes,
                            tool_calls=caller.calls, latency_ms=round((time.perf_counter() - t0) * 1000, 1))
