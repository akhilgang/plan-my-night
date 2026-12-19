"""Run the rule-based planner on the 10 fixed baseline prompts, live. One Swiggy session, a pause between prompts.

    uv run python scripts/run_planner_eval.py [--prompt N] [--pause 15]

Writes traces/planner-eval-<run>.json and prints a markdown table for docs/results.md. Read-only.
"""

from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import json
import sys
import time
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from scripts.baseline_single_agent import PROMPTS  # noqa: E402  (also loads .env)
import yaml  # noqa: E402

from core.agents.specialists import resolve_context  # noqa: E402
from core.intent import parse_sentence  # noqa: E402
from core.llm import optional_groq  # noqa: E402
from core.narrator import plan_title  # noqa: E402
from core.mcp_clients import SwiggyMCP  # noqa: E402
from core.planner import friendly_error, plan_night  # noqa: E402

SETTINGS = yaml.safe_load((ROOT / "config" / "settings.yaml").read_text())
BASKET = yaml.safe_load((ROOT / "config" / "morning_basket.yaml").read_text())


def rate_limited(notes: list[str]) -> bool:
    """A finder swallowed a 429: stop the run rather than send more calls into a blocked gateway."""
    return any("429" in n or "Too Many Requests" in n for n in notes)


class Counting:
    def __init__(self, mcp):
        self.mcp, self.calls = mcp, 0

    async def call(self, *a, **kw):
        self.calls += 1
        return await self.mcp.call(*a, **kw)


async def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--prompt", type=int, choices=range(len(PROMPTS)))
    ap.add_argument("--pause", type=float, default=15)
    a = ap.parse_args()
    groq = optional_groq()
    models = SETTINGS.get("groq_text_models", [])
    today = dt.datetime.now(ZoneInfo("Asia/Kolkata")).date()
    rows = []
    try:
        async with SwiggyMCP() as mcp:
            ctx = await resolve_context(mcp)
            for i, (_area, prompt) in enumerate(PROMPTS):
                if a.prompt is not None and i != a.prompt:
                    continue
                if rows:
                    await asyncio.sleep(a.pause)
                g0 = groq.stats.requests if groq else 0
                t0 = time.perf_counter()
                req, _draft, problems = await parse_sentence(prompt, today, groq, models)
                row = {"prompt_id": i, "prompt": prompt, "parsed": req is not None, "problems": problems}
                if req is not None:
                    counted = Counting(mcp)
                    res = await plan_night(req, counted, ctx, SETTINGS, BASKET, groq=groq)
                    p0 = res.plans[0] if res.plans else None
                    row.update(
                        plans=len(res.plans), no_plan=res.no_plan.reason if res.no_plan else None,
                        complete=sum(1 for p in res.plans if p.table and (p.dessert or not req.want_dessert)),
                        top=p0 and {"event": p0.event.title if p0.event else None, "title": plan_title(p0), "dinner": p0.table.name if p0.table else None,
                                    "dessert": p0.dessert.restaurant if p0.dessert else None, "total": p0.total,
                                    "budget": p0.budget, "flags": p0.flags, "why": p0.why},
                        swiggy_calls=counted.calls, notes=res.notes)
                row.update(groq_requests=(groq.stats.requests - g0) if groq else 0,
                           latency_s=round(time.perf_counter() - t0, 1))
                rows.append(row)
                print(f"[{i}] parsed={row['parsed']} plans={row.get('plans')} complete={row.get('complete')} "
                      f"no_plan={row.get('no_plan')} swiggy={row.get('swiggy_calls')} groq={row['groq_requests']} "
                      f"{row['latency_s']}s  {(row.get('top') or {}).get('title', '')}", flush=True)
                if rate_limited(row.get("notes") or []):
                    row["rate_limited"] = True
                    print("Swiggy started rate-limiting mid-run; stopping here (this prompt's result is partial).")
                    break
    except (Exception, asyncio.CancelledError) as e:
        print(friendly_error(e))
    out = ROOT / "traces" / f"planner-eval-{dt.datetime.now():%Y%m%d-%H%M%S}.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(rows, ensure_ascii=False, indent=1, default=str))
    print("\n| # | parsed | plans | complete | top plan | ₹ total / budget | Swiggy calls | Groq | time |")
    print("|---|---|---|---|---|---|---|---|---|")
    for r in rows:
        t = r.get("top") or {}
        print(f"| {r['prompt_id']} | {'yes' if r['parsed'] else 'no'} | {r.get('plans', '-')} | {r.get('complete', '-')} | "
              f"{t.get('title', r.get('no_plan') or '-')} | {t.get('total', '-')} / {t.get('budget', '-')} | "
              f"{r.get('swiggy_calls', '-')} | {r['groq_requests']} | {r['latency_s']} s |")
    print(f"\nresults: {out.relative_to(ROOT)}")
    return 0 if rows else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
