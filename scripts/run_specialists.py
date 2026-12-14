"""Phase 2 check: run each specialist on its own against live Swiggy MCP, 3 sample requests each.

    uv run python scripts/run_specialists.py [--server scenes|dineout|food|instamart] [--sample 0|1|2]

Needs ANTHROPIC_API_KEY (or an `ant auth login` profile) and a Swiggy login. Read-only: specialists
hold no write tools. Prints hydrated options (every number from a tool result) and per-run metrics;
traces go to traces/<run_id>.jsonl.
"""

from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import yaml  # noqa: E402
from dotenv import load_dotenv  # noqa: E402

load_dotenv()

import anthropic  # noqa: E402

from core.agents.specialists import resolve_context, run_specialist  # noqa: E402
from core.mcp_clients import SwiggyMCP  # noqa: E402
from core.schemas import NightRequest, TimeWindow  # noqa: E402
from core.tracer import Tracer  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
SETTINGS = yaml.safe_load((ROOT / "config" / "settings.yaml").read_text())
# Public neighbourhood centroids (Bengaluru). The intent parser (Phase 4) will own this mapping.
AREAS = {"Indiranagar": (12.9719, 77.6412), "Koramangala": (12.9352, 77.6245), "HSR Layout": (12.9116, 77.6474)}


def next_weekday(wd: int) -> dt.date:
    today = dt.date.today()
    return today + dt.timedelta(days=(wd - today.weekday()) % 7 or 7)


def sample(area: str, **kw) -> NightRequest:
    lat, lng = AREAS[area]
    return NightRequest(area=area, area_lat=lat, area_lng=lng, **kw)


SAT, FRI, SUN = next_weekday(5), next_weekday(4), next_weekday(6)
SAMPLES: dict[str, list[NightRequest]] = {
    "scenes": [
        sample("Indiranagar", date=SAT, party_size=2, budget_inr=2500, vibe=["stand-up comedy"]),
        sample("Koramangala", date=FRI, party_size=4, budget_inr=6000, vibe=["live music"]),
        sample("Indiranagar", date=SUN, party_size=2, budget_inr=3000, vibe=["workshop", "something different"],
               time_window=TimeWindow(start=dt.time(11), end=dt.time(23))),
    ],
    "dineout": [
        sample("Indiranagar", date=SAT, party_size=2, budget_inr=2500, dinner_prefs=["italian"]),
        sample("Koramangala", date=FRI, party_size=4, budget_inr=6000, dinner_prefs=["north indian", "rooftop"]),
        sample("HSR Layout", date=SUN, party_size=2, budget_inr=1500, dinner_prefs=["south indian"]),
    ],
    "food": [
        sample("Indiranagar", date=SAT, party_size=2, budget_inr=2500, dessert_prefs=["brownie"]),
        sample("Indiranagar", date=FRI, party_size=4, budget_inr=6000, dessert_prefs=["gelato", "ice cream"]),
        sample("Indiranagar", date=SUN, party_size=1, budget_inr=800, dessert_prefs=["something with chocolate"]),
    ],
    "instamart": [
        sample("Indiranagar", date=SAT, party_size=2, budget_inr=2500),
        sample("Indiranagar", date=FRI, party_size=4, budget_inr=6000),
        sample("Indiranagar", date=SUN, party_size=1, budget_inr=800),
    ],
}


def show(res) -> None:
    print(f"  -> {len(res.options)} options | tools {res.tool_calls} | tokens in/out "
          f"{res.input_tokens}/{res.output_tokens} | {res.latency_ms/1000:.1f}s | rejected {res.rejected}")
    if res.notes:
        print(f"     notes: {res.notes[:200]}")
    for o in res.options:
        d = o.model_dump(mode="json", exclude={"sources"})
        if res.server == "instamart":
            for c in ["yogurt", "dark_chocolate"]:
                ch = d[c]["chosen"]
                print(f"     {c}: {ch['name'] + ' ₹' + str(ch['unit_price']) + ' x' + str(ch['quantity']) if ch else d[c]['note']}")
            for f in d["fruits"]:
                ch = f["chosen"]
                print(f"     fruit: {ch['name'] + ' ₹' + str(ch['unit_price']) + ' x' + str(ch['quantity']) if ch else f['note']}")
            print(f"     total ₹{d['total']} (min ₹{d['min_order']} met: {d['meets_min_order']}) {d['top_up_note']}")
        elif res.server == "scenes":
            print(f"     {d['title'][:50]} | {d['ticket_name'][:30]} | {d['start']} | ₹{d['price_per_person']}/person | {d['venue']}")
        elif res.server == "dineout":
            first = d["slots"][0]["time"] if d["slots"] else "no slots in window"
            print(f"     {d['name'][:40]} | ₹{d['cost_for_two']} for two | {d['distance_km_from_area']} km | "
                  f"{len(d['slots'])} slots, first {first}")
        else:
            items = ", ".join(f"{i['name'][:25]} ₹{i['price']}x{i['quantity']}" for i in d["items"])
            print(f"     {d['restaurant'][:35]} | {items} | ₹{d['est_total']} + fees | ETA {d['eta_minutes']} min")


async def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--server", choices=list(SAMPLES))
    ap.add_argument("--sample", type=int, choices=[0, 1, 2])
    a = ap.parse_args()
    client = anthropic.AsyncAnthropic()
    try:
        await client.models.retrieve(SETTINGS["models"]["specialist"])
    except (TypeError, anthropic.AuthenticationError) as e:
        print("Claude API credentials missing or invalid. Run `ant auth login` or set ANTHROPIC_API_KEY.\n"
              f"({type(e).__name__})", file=sys.stderr)
        return 2
    tracer = Tracer()
    model = SETTINGS["models"]["specialist"]
    async with SwiggyMCP(tracer=tracer) as mcp:
        ctx = await resolve_context(mcp)
        for server, reqs in SAMPLES.items():
            if a.server and server != a.server:
                continue
            for i, req in enumerate(reqs):
                if a.sample is not None and i != a.sample:
                    continue
                print(f"\n[{server} #{i}] {req.area} {req.date} party={req.party_size} "
                      f"{req.vibe or req.dinner_prefs or req.dessert_prefs or 'breakfast basket'}")
                show(await run_specialist(server, req, mcp, client, model=model, ctx=ctx, tracer=tracer))
    print(f"\ntrace: {tracer.path.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
