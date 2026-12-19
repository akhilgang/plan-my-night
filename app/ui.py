"""HTML pieces for the Streamlit page. Pure functions over plan objects; every string is escaped."""

from __future__ import annotations

import datetime as dt
from html import escape

from core.schemas import NightRequest, Plan

COLOR = {"scenes": "#6C5CE7", "dineout": "#E0457B", "food": "#F08A24", "instamart": "#20A464"}
LABEL = {"scenes": "Event", "dineout": "Dinner", "food": "Dessert", "instamart": "Breakfast"}
BADGE = {"food": "Powered by Swiggy", "dineout": "Powered by Dineout", "instamart": "Powered by Instamart"}

CSS = """
<style>
.block-container {padding-top: 2rem; max-width: 1280px;}
.hero h1 {font-size: 2.4rem; margin-bottom: 0;}
.hero p {color: #666; margin-top: .2rem;}
.pills {display:flex; flex-wrap:wrap; gap:.4rem; margin:.4rem 0 1rem;}
.pill {background:#F1EFFD; color:#3D3480; border-radius:999px; padding:.15rem .7rem; font-size:.85rem;}
.rank {display:inline-block; background:#6C5CE7; color:white; border-radius:6px; padding:0 .45rem;
       font-size:.75rem; margin-bottom:.3rem;}
.why {color:#444; font-style:italic; font-size:.95rem;}
.tl {height:34px; background:#F6F6F8; border-radius:8px; margin:.6rem 0 .2rem; padding:0 10px;}
.tl-in {position:relative; height:100%;}
.tl-block {position:absolute; top:6px; height:22px; border-radius:6px; color:white; font-size:.72rem;
           padding:2px 6px; overflow:hidden; white-space:nowrap; text-overflow:ellipsis;}
.tl-pin {position:absolute; top:4px; width:4px; height:26px; border-radius:2px;}
.tl-ticks {position:relative; height:14px; font-size:.65rem; color:#999; margin:0 10px;}
.tl-ticks span {position:absolute; transform:translateX(-50%);}
.tomorrow {display:inline-block; border:1px dashed #20A464; color:#157A49; border-radius:6px;
           padding:.1rem .5rem; font-size:.8rem; margin:.3rem 0;}
.bar {display:flex; height:12px; border-radius:6px; overflow:hidden; background:#EEE;}
.legend {font-size:.78rem; color:#555; margin-top:4px;}
.stop {margin:.35rem 0; line-height:1.3;}
.stop b {display:inline-block; min-width:4.6rem;}
.badge {font-size:.7rem; color:#888; border:1px solid #DDD; border-radius:4px; padding:0 .3rem; margin-left:.3rem;}
.flag {display:inline-block; background:#FFF4E5; color:#8A5A00; border-radius:4px; padding:0 .4rem;
       font-size:.75rem; margin:.1rem .2rem 0 0;}
</style>
"""


def clock(t: dt.datetime) -> str:
    return t.strftime("%I:%M %p").lstrip("0")


def pills_html(req: NightRequest) -> str:
    items = [req.area, f"{req.date:%a %d %b}", f"{req.party_size} {'person' if req.party_size == 1 else 'people'}",
             f"₹{req.budget_inr:,}"] + req.vibe + req.dinner_prefs + req.dessert_prefs
    return '<div class="pills">' + "".join(f'<span class="pill">{escape(str(i))}</span>' for i in items) + "</div>"


def timeline_html(p: Plan) -> str:
    day = [t for t in p.timeline if t.kind != "breakfast"]
    ref = day[0].start if day else p.timeline[0].start
    t0 = min([t.start for t in day] + [ref.replace(hour=17, minute=0)])
    t0 = t0.replace(minute=0)
    t1 = max([(t.end or t.start) for t in day] + [ref.replace(hour=23, minute=59)])
    span = (t1 - t0).total_seconds() or 1
    pos = lambda t: 100 * (t - t0).total_seconds() / span  # noqa: E731
    parts = []
    for t in day:
        name = escape(t.title)
        if t.end:
            left, width = pos(t.start), max(pos(t.end) - pos(t.start), 4)
            parts.append(f'<div class="tl-block" title="{name}" style="left:{left:.1f}%;width:{width:.1f}%;'
                         f'background:{COLOR[t.server]}">{name}</div>')
        else:
            parts.append(f'<div class="tl-pin" title="{name} at {clock(t.start)}" style="left:{pos(t.start):.1f}%;'
                         f'background:{COLOR[t.server]}"></div>')
    hours = range(t0.hour, 24, 2 if (24 - t0.hour) > 8 else 1)
    ticks = "".join(f'<span style="left:{pos(t0.replace(hour=h)):.1f}%">{dt.time(h).strftime("%I %p").lstrip("0")}</span>'
                    for h in hours)
    breakfast = next((t for t in p.timeline if t.kind == "breakfast"), None)
    tomorrow = (f'<div class="tomorrow">Tomorrow {clock(breakfast.start)} · Breakfast basket ready to order</div>'
                if breakfast else "")
    return f'<div class="tl"><div class="tl-in">{"".join(parts)}</div></div><div class="tl-ticks">{ticks}</div>{tomorrow}'


def cost_bar_html(p: Plan) -> str:
    by: dict[str, int] = {}
    for c in p.costs:
        by[c.server] = by.get(c.server, 0) + c.amount
    budget = max(p.budget, 1)
    segs = "".join(f'<div title="{LABEL[s]} ₹{v:,}" style="width:{100 * v / budget:.2f}%;background:{COLOR[s]}"></div>'
                   for s, v in by.items())
    legend = " · ".join(f'<span style="color:{COLOR[s]}">■</span> {LABEL[s]} ₹{v:,}' for s, v in by.items())
    return f'<div class="bar">{segs}</div><div class="legend">{legend} · <b>₹{p.slack:,} left</b></div>'


def stops_html(p: Plan) -> str:
    rows = []
    evening = min(t.start.date() for t in p.timeline)
    for t in p.timeline:
        if t.kind == "breakfast":
            when = f"Tomorrow {clock(t.start)}"
        else:
            when = clock(t.start) + (" (next day)" if t.start.date() > evening else "")
        badge = f'<span class="badge">{BADGE[t.server]}</span>' if t.server in BADGE else ""
        extra = ""
        if t.kind == "event" and p.event:
            extra = f" · {escape(p.event.venue)}" + (f", {escape(p.event.area)}" if p.event.area else "")
        if t.kind == "dinner" and p.travel_km is not None:
            where = "the venue" if p.event else escape(p.area or "your area")
            extra = f" · {p.travel_km:.1f} km from {where}"
        rows.append(f'<div class="stop"><b>{when}</b> <span style="color:{COLOR[t.server]}">●</span> '
                    f'{LABEL[t.server]}: {escape(t.title)}{extra}{badge}</div>')
    return "".join(rows)


def flags_html(p: Plan) -> str:
    return "".join(f'<span class="flag">{escape(f)}</span>' for f in p.flags)


HOW_IT_WORKS = """
<div style="font-size:.9rem;color:#444;line-height:1.5">
<b>How this plan was made</b><br>
1. <b>Your sentence</b> becomes area, date, people, budget and interests (checked in code).<br>
2. <b>Swiggy Scenes</b>: events on that date with tickets left.<br>
3. <b>Swiggy Dineout</b>: tables near each venue, 30 min before or 15 min after the show.<br>
4. <b>Swiggy Food</b>: a dessert from one restaurant, timed for when you get home.<br>
5. <b>Instamart</b>: tomorrow's breakfast, your usual brands first.<br>
6. <b>Solver</b>: fits time, distance and budget; drops dessert before breakfast if money is tight; if no event fits, plans dinner near you instead.<br>
<span style="color:#888">Every price, time and slot comes from Swiggy's own results.</span>
</div>
"""
