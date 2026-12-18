"""Plan My Night — Streamlit page: one sentence (or the form) in, up to 3 evening plans out. Read-only.

    uv run streamlit run app/streamlit_app.py
"""

from __future__ import annotations

import asyncio
import datetime as dt
import os
import sys
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import streamlit as st  # noqa: E402
import yaml  # noqa: E402
from dotenv import load_dotenv  # noqa: E402

load_dotenv()

from core import intent, planner  # noqa: E402
from core.areas import AREAS, resolve_area  # noqa: E402
from core.llm import optional_groq  # noqa: E402
from core.schemas import Plan, PlanResult  # noqa: E402

SETTINGS = yaml.safe_load((ROOT / "config" / "settings.yaml").read_text())
BASKET = yaml.safe_load((ROOT / "config" / "morning_basket.yaml").read_text())
BADGE = {"food": "Powered by Swiggy", "dineout": "Powered by Dineout", "instamart": "Powered by Instamart", "scenes": ""}
COLOR = {"scenes": "#7B61FF", "dineout": "#E2557B", "food": "#FC8019", "instamart": "#2BB673"}
LABEL = {"scenes": "Event", "dineout": "Dinner", "food": "Dessert", "instamart": "Breakfast"}

st.set_page_config(page_title="Plan My Night", page_icon="🌙", layout="wide")


def today_ist() -> dt.date:
    return dt.datetime.now(ZoneInfo("Asia/Kolkata")).date()


def clock(t: dt.datetime) -> str:
    return t.strftime("%I:%M %p").lstrip("0")


def run(req) -> None:
    with st.spinner("Checking events, tables, desserts and tomorrow's breakfast on Swiggy…"):
        try:
            st.session_state.result = asyncio.run(planner.run_plan(req, SETTINGS, BASKET, groq=optional_groq()))
            st.session_state.req = req
            st.session_state.pop("form_draft", None)
        except Exception as e:  # session start / transport
            st.session_state.result = None
            st.error(planner.friendly_error(e))


def cost_bar(p: Plan) -> str:
    by: dict[str, int] = {}
    for c in p.costs:
        by[c.server] = by.get(c.server, 0) + c.amount
    segs = "".join(f'<div title="{LABEL[s]} ₹{v:,}" style="width:{100 * v / max(p.budget, 1):.1f}%;'
                   f'background:{COLOR[s]};height:100%"></div>' for s, v in by.items())
    legend = " · ".join(f'<span style="color:{COLOR[s]}">■</span> {LABEL[s]} ₹{v:,}' for s, v in by.items())
    return (f'<div style="display:flex;height:12px;border-radius:6px;overflow:hidden;background:#eee">{segs}</div>'
            f'<div style="font-size:0.8em;margin-top:4px">{legend}</div>')


def card(i: int, p: Plan) -> None:
    with st.container(border=True):
        st.markdown(f"#### Plan {i}: {p.event.title}")
        st.markdown(f"_{p.why}_")
        st.markdown(cost_bar(p), unsafe_allow_html=True)
        st.markdown(f"**₹{p.total:,}** of ₹{p.budget:,} · ₹{p.slack:,} left")
        for t in p.timeline:
            when = f"Tomorrow {clock(t.start)}" if t.kind == "breakfast" else clock(t.start)
            st.markdown(f"**{when}** · {LABEL[t.server]}: {t.title}")
            if BADGE[t.server]:
                st.caption(BADGE[t.server])
        with st.expander("Costs"):
            for c in p.costs:
                st.markdown(f"₹{c.amount:,}{' (estimate)' if c.estimate else ''} · {c.label}")
        if p.basket and not p.basket.meets_min_order:
            st.caption(p.basket.top_up_note or "Basket is below Instamart's minimum order.")
        if p.flags:
            st.caption("⚑ " + ", ".join(p.flags))


def show(res: PlanResult) -> None:
    if res.no_plan:
        st.error(f"No plan fits: {res.no_plan.detail}")
    cols = st.columns(max(1, len(res.plans)))
    for i, (col, p) in enumerate(zip(cols, res.plans), 1):
        with col:
            card(i, p)
    if res.notes:
        with st.expander("What didn't work"):
            for n in res.notes:
                st.caption(n)


def form(draft: intent.IntentDraft, problems: dict[str, str]) -> None:
    if problems.get("_") == "llm_unavailable":
        st.warning("I couldn't read the sentence right now, so fill in the details below.")
    else:
        for k, v in problems.items():
            st.warning(f"{k.replace('_inr', '').replace('_', ' ').capitalize()}: {v}")
    names = list(AREAS)
    hit = resolve_area(draft.area or "")
    with st.form("details"):
        area = st.selectbox("Area", names, index=names.index(hit[0]) if hit else 0, key="f_area")
        date = st.date_input("Date", value=draft.date or today_ist(), key="f_date")
        party = st.number_input("People", 1, 10, value=draft.party_size or 2, key="f_party")
        budget = st.number_input("Budget for the evening (₹)", 0, 100000, value=draft.budget_inr or 0, step=100,
                                 key="f_budget")
        vibe = st.text_input("What kind of event?", ", ".join(draft.vibe), key="f_vibe")
        dinner = st.text_input("Dinner preferences", ", ".join(draft.dinner_prefs), key="f_dinner")
        dessert = st.text_input("Dessert preferences", ", ".join(draft.dessert_prefs), key="f_dessert")
        if st.form_submit_button("Plan my night", key="f_submit"):
            split = lambda s: [x.strip() for x in s.split(",") if x.strip()]  # noqa: E731
            d = intent.IntentDraft(area=area, date=date, party_size=int(party), budget_inr=int(budget), vibe=split(vibe),
                                   dinner_prefs=split(dinner), dessert_prefs=split(dessert))
            req, probs = intent.validate_draft(d, st.session_state.get("sentence", ""), today_ist())
            if req is None:
                st.session_state.form_draft = (d, probs)
                st.rerun()
            else:
                run(req)


st.title("🌙 Plan My Night")
if os.environ.get("DEMO_MODE", "true").lower() != "false":
    st.info("Demo mode: Plan My Night only finds and prices options. Nothing is booked or ordered.")

st.text_input("Describe your evening", placeholder="Date night Saturday in Indiranagar, 2 people, ₹2,500, stand-up comedy",
              key="sentence")
if st.button("Plan my night", key="go", type="primary"):
    req, draft, problems = asyncio.run(intent.parse_sentence(st.session_state.sentence, today_ist(), optional_groq(),
                                                             SETTINGS.get("groq_text_models", [])))
    st.session_state.result = None
    if req is None:
        st.session_state.form_draft = (draft, problems)
    else:
        run(req)

if st.session_state.get("form_draft"):
    form(*st.session_state.form_draft)
if st.session_state.get("result"):
    show(st.session_state.result)
