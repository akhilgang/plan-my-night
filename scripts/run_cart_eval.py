"""Run 10 dishes against live Instamart and write a short report. Stops at the first rate limit.

    GROQ_API_KEY=... uv run python scripts/run_cart_eval.py [--no-groq]

Writes docs/eval/cart_eval_<timestamp>.md (no address or order history in it).
"""
from __future__ import annotations

import argparse
import asyncio
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import yaml  # noqa: E402
from dotenv import load_dotenv  # noqa: E402

load_dotenv()

from recipe_cart.llm import optional_groq  # noqa: E402
from recipe_cart.pipeline import plan_cart  # noqa: E402
from recipe_cart.render import render_text  # noqa: E402
from recipe_cart.swiggy.client import SwiggyMCP  # noqa: E402

SETTINGS = yaml.safe_load((ROOT / "config" / "settings.yaml").read_text())

DISHES = [
    "Paneer butter masala for 4, under ₹600",
    "dal tadka for 2",
    "chicken curry for 4",
    "masala omelette for 2",
    "veg pulao for 3 under 400",
    "curd rice for 2",
    "pav bhaji for 4",
    "egg fried rice for 2",
    "palak paneer for 2",
    "poha for 3",
]


async def run_eval(mcp, dishes, groq=None, models=None):
    rows = []
    for d in dishes:
        r = await plan_cart(d, mcp, groq=groq, models=models)
        rows.append((d, r))
        if r.rate_limited:
            break
    return rows


def report(rows) -> str:
    out = ["# Recipe Cart eval", "", f"Run {time.strftime('%Y-%m-%d %H:%M %Z')}.", "",
           "| Dish | Source | Lines | Missing | Total | Calls | Seconds | Notes |",
           "|---|---|---|---|---|---|---|---|"]
    for d, r in rows:
        p = r.proposal
        out.append(f"| {d} | {r.request.source if r.request else '-'} | {len(p.lines) if p else 0} "
                   f"| {len(p.missing) if p else '-'} | {('₹%g' % p.total) if p else '-'} | {r.calls} "
                   f"| {r.seconds:.1f} | {'; '.join(r.notes)[:120]} |")
    secs = [r.seconds for _, r in rows if r.proposal]
    out += ["", f"{sum(1 for _, r in rows if r.proposal and r.proposal.lines)}/{len(rows)} carts with products; "
            f"median {statistics.median(secs):.1f}s" if secs else "", ""]
    if rows and rows[-1][1].rate_limited:
        out.append(f"Stopped at the rate limit after {len(rows)} dishes.")
    for d, r in rows:
        out += ["", f"## {d}", "", "```", render_text(r), "```"]
    return "\n".join(out) + "\n"


async def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-groq", action="store_true")
    a = ap.parse_args()
    groq = None if a.no_groq else optional_groq()
    try:
        async with SwiggyMCP(servers=("instamart",)) as mcp:
            rows = await run_eval(mcp, DISHES, groq, SETTINGS["groq_text_models"])
    finally:
        if groq:
            await groq.aclose()
    path = ROOT / "docs" / "eval" / f"cart_eval_{time.strftime('%Y%m%d-%H%M')}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(report(rows))
    print(report(rows).split("\n## ")[0])
    print(f"wrote {path.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
