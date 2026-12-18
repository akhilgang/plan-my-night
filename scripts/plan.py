"""Plan an evening from one sentence (Groq parses it) or from flags (no LLM needed).

    uv run python scripts/plan.py "Date night Saturday in Indiranagar, 2 people, ₹2500, stand-up comedy"
    uv run python scripts/plan.py --area Indiranagar --date 2026-12-19 --party 2 --budget 2500 --vibe "stand-up comedy"

Read-only: finds and prices options; never books or orders. Groq is optional (GROQ_API_KEY).
"""

from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import logging
import sys
import time
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import yaml  # noqa: E402
from dotenv import load_dotenv  # noqa: E402

load_dotenv()

from core.agents.specialists import resolve_context  # noqa: E402
from core.intent import IntentDraft, parse_sentence, validate_draft  # noqa: E402
from core.llm import optional_groq  # noqa: E402
from core.mcp_clients import SwiggyMCP  # noqa: E402
from core.planner import friendly_error, plan_night  # noqa: E402
from core.schemas import PlanResult  # noqa: E402

SETTINGS = yaml.safe_load((ROOT / "config" / "settings.yaml").read_text())
BASKET = yaml.safe_load((ROOT / "config" / "morning_basket.yaml").read_text())
FLAG = {"area": "--area", "date": "--date YYYY-MM-DD", "party_size": "--party N", "budget_inr": "--budget INR"}


def today_ist() -> dt.date:
    return dt.datetime.now(ZoneInfo("Asia/Kolkata")).date()


def show(res: PlanResult) -> None:
    if res.no_plan:
        print(f"No plan: {res.no_plan.reason} — {res.no_plan.detail}")
    for i, p in enumerate(res.plans, 1):
        print(f"\n━━ Plan {i}: {p.event.title} ━━  ₹{p.total:,} of ₹{p.budget:,} (₹{p.slack:,} left)")
        print(f"   {p.why}")
        for t in p.timeline:
            when = t.start.strftime("%a %I:%M %p").replace(" 0", " ")
            print(f"   {when:>13}  {t.kind:<9} {t.title}  [{t.server}]")
        for c in p.costs:
            print(f"   ₹{c.amount:>6,}{'~' if c.estimate else ' '} {c.label}")
        if p.flags:
            print(f"   ⚑ {', '.join(p.flags)}")
    if res.notes:
        print("\nnotes: " + " | ".join(res.notes))
    print("\nPowered by Swiggy · Powered by Dineout · Powered by Instamart   (~ = estimate)")


async def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("sentence", nargs="?")
    ap.add_argument("--area")
    ap.add_argument("--date", type=dt.date.fromisoformat)
    ap.add_argument("--party", type=int)
    ap.add_argument("--budget", type=int)
    ap.add_argument("--vibe", nargs="*", default=[])
    ap.add_argument("--dinner", nargs="*", default=[])
    ap.add_argument("--dessert", nargs="*", default=[])
    ap.add_argument("--no-dinner", action="store_true")
    ap.add_argument("--no-dessert", action="store_true")
    a = ap.parse_args()
    logging.basicConfig(level=logging.WARNING, format="%(message)s")
    groq = optional_groq()
    today = today_ist()

    if a.sentence:
        req, draft, problems = await parse_sentence(a.sentence, today, groq, SETTINGS.get("groq_text_models", []))
    else:
        draft = IntentDraft(area=a.area, date=a.date, party_size=a.party, budget_inr=a.budget, vibe=a.vibe,
                            dinner_prefs=a.dinner, dessert_prefs=a.dessert, want_dinner=not a.no_dinner,
                            want_dessert=not a.no_dessert)
        req, problems = validate_draft(draft, "", today)
    if req is None:
        if problems.get("_") == "llm_unavailable":
            print("Couldn't read the sentence (Groq unavailable). Use flags instead:")
        else:
            print("Some details are missing or unclear:")
            for k, v in problems.items():
                print(f"  {k}: {v}")
        got = {k: v for k, v in draft.model_dump().items() if v not in (None, [], True)}
        if got:
            print(f"  understood so far: {got}")
        print("  " + " ".join(FLAG.values()) + " [--vibe ...] [--dinner ...] [--dessert ...]")
        return 2

    print(f"{req.area} · {req.date:%a %d %b} · {req.party_size} people · ₹{req.budget_inr:,} · "
          f"{', '.join(req.vibe) or 'any event'}")
    t0 = time.perf_counter()
    try:
        async with SwiggyMCP() as mcp:
            ctx = await resolve_context(mcp)
            res = await plan_night(req, mcp, ctx, SETTINGS, BASKET, groq=groq)
    except (Exception, asyncio.CancelledError) as e:   # session start / transport failures
        print(friendly_error(e))
        return 1
    show(res)
    print(f"({time.perf_counter() - t0:.1f}s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
