"""NightRequest -> PlanResult: rule-based finders, deterministic solver, why-lines.

Scenes, Food and Instamart run in parallel. Dineout starts as soon as Scenes is done and searches around the
chosen venues (dinner must be within max_dinner_distance_km of the venue, and Scenes events are city-wide).
"""

from __future__ import annotations

import asyncio

from core.agents.specialists import resolve_context
from core.finders import run_finder
from core.mcp_clients import SwiggyMCP
from core.narrator import narrate
from core.schemas import NightRequest, PlanResult, SpecialistResult
from core.solver import origin_key, solve

MAX_DINNER_VENUES = 2
DEFAULT_MAX_CONCURRENT = 4


class Throttled:
    """Caps Swiggy calls in flight (rate-limits doc: keep concurrency reasonable, no large parallel bursts)."""

    def __init__(self, mcp, max_concurrent: int = DEFAULT_MAX_CONCURRENT):
        self.mcp = mcp
        self._sem = asyncio.Semaphore(max_concurrent)

    async def call(self, server: str, name: str, args: dict | None = None, **kw):
        async with self._sem:
            return await self.mcp.call(server, name, args, **kw)


async def _safe(server: str, coro, notes: list[str]) -> SpecialistResult:
    try:
        r = await coro
    except Exception as e:  # a finder bug must not sink the whole plan
        notes.append(f"{server}: {type(e).__name__}: {str(e)[:160]}")
        return SpecialistResult(server=server, options=[])
    if r.notes:
        notes.append(f"{server}: {r.notes}")
    return r


async def _dinner_near_venues(req: NightRequest, scenes_task, mcp, ctx, cfg, notes) -> SpecialistResult:
    events = (await scenes_task).options
    venues: list[tuple[str, float, float, str | None]] = []
    for e in events:
        if e.lat is not None and e.lng is not None and (e.lat, e.lng) not in [(v[1], v[2]) for v in venues]:
            venues.append((e.area or e.venue, e.lat, e.lng, origin_key(e.lat, e.lng)))
    venues = venues[:MAX_DINNER_VENUES]
    if not venues or any(e.lat is None or e.lng is None for e in events):
        # no venue coordinates for some event: also search the request area, where the solver's fallback measures from
        venues.append((req.area, req.area_lat, req.area_lng, None))
    # Search where the venue is: its locality (Dineout's documented area query) at its coordinates
    runs = await asyncio.gather(*(_safe("dineout", run_finder("dineout", req.model_copy(update={
        "area": area, "area_lat": lat, "area_lng": lng}), mcp, ctx, cfg), notes) for area, lat, lng, _ in venues))
    seen, options = set(), []
    for r, (*_, origin) in zip(runs, venues):
        for o in r.options:
            if o.restaurant_id not in seen:
                seen.add(o.restaurant_id)
                options.append(o.model_copy(update={"search_origin": origin}))
    return SpecialistResult(server="dineout", options=options, tool_calls=sum(r.tool_calls for r in runs))


async def _none(server: str) -> SpecialistResult:
    return SpecialistResult(server=server, options=[])


async def plan_night(req: NightRequest, mcp, ctx: dict, settings: dict, basket_cfg: dict, groq=None) -> PlanResult:
    cfg = settings.get("solver", {})
    mcp = Throttled(mcp, int((settings.get("swiggy") or {}).get("max_concurrent_calls", DEFAULT_MAX_CONCURRENT)))
    notes: list[str] = []
    models = settings.get("groq_text_models", [])
    scenes = asyncio.ensure_future(
        _safe("scenes", run_finder("scenes", req, mcp, ctx, cfg, groq=groq, models=models), notes) if req.want_event
        else _none("scenes"))
    basket_t = _safe("instamart", run_finder("instamart", req, mcp, ctx, basket_cfg), notes)
    food_t = _safe("food", run_finder("food", req, mcp, ctx, cfg), notes) if req.want_dessert else None
    dine_t = _dinner_near_venues(req, scenes, mcp, ctx, cfg, notes) if req.want_dinner else None
    ev, basket_r, food, dine = await asyncio.gather(scenes, basket_t, food_t or _none("food"), dine_t or _none("dineout"))

    basket = basket_r.options[0] if basket_r.options else None
    tables = list(dine.options)
    result = solve(req, ev.options, tables, food.options, basket, cfg)
    if (req.want_dinner and basket is not None and not any(p.event for p in result.plans)
            and not any(t.search_origin is None for t in tables)):
        # no event plan, and every table was measured from a venue: search near the requested area and re-solve
        area = await _safe("dineout", run_finder("dineout", req, mcp, ctx, cfg), notes)
        tables += area.options   # same restaurant may appear twice: once measured from a venue, once from the area
        result = solve(req, ev.options, tables, food.options, basket, cfg)
    result.notes = notes
    if result.plans:
        await narrate(result.plans, groq, settings.get("groq_text_models", []))
    return result


async def run_plan(req: NightRequest, settings: dict, basket_cfg: dict, groq=None) -> PlanResult:
    """One Swiggy session (domains initialised one at a time, address resolved once), then plan_night."""
    async with SwiggyMCP() as mcp:
        ctx = await resolve_context(mcp)
        return await plan_night(req, mcp, ctx, settings, basket_cfg, groq=groq)


def _leaves(e: BaseException):
    if isinstance(e, BaseExceptionGroup):
        for x in e.exceptions:
            yield from _leaves(x)
    else:
        yield e


def friendly_error(e: BaseException) -> str:
    """One line for the user when the Swiggy session can't start or breaks."""
    leaves = list(_leaves(e))
    if any(getattr(getattr(x, "response", None), "status_code", 0) == 429 for x in leaves):
        return "Swiggy is rate-limiting this account right now. Wait a few minutes and try again."
    if any("401" in str(x) or "Unauthorized" in str(x) for x in leaves):
        return "Your Swiggy login has expired. Log in again: uv run python scripts/auth_login.py"
    return ("Plan My Night couldn't connect to Swiggy (it may be rate-limiting this account). "
            "Wait a few minutes and try again.")
