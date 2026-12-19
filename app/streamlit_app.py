"""Plan My Night — Streamlit page: one sentence (or the form) in, up to 3 evening plans out. Read-only.

    uv run streamlit run app/streamlit_app.py
"""

from __future__ import annotations

import asyncio
import datetime as dt
import os
import sys
from html import escape
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import streamlit as st  # noqa: E402
import yaml  # noqa: E402
from dotenv import load_dotenv  # noqa: E402

load_dotenv()

from app.ui import CSS, HOW_IT_WORKS, cost_bar_html, flags_html, pills_html, stops_html, timeline_html  # noqa: E402
from core import demo, intent, planner  # noqa: E402
from core.areas import AREAS, resolve_area  # noqa: E402
from core.llm import optional_groq  # noqa: E402
from core.narrator import plan_title  # noqa: E402
from core.schemas import Plan, PlanResult, TimeWindow  # noqa: E402

SETTINGS = yaml.safe_load((ROOT / "config" / "settings.yaml").read_text())
BASKET = yaml.safe_load((ROOT / "config" / "morning_basket.yaml").read_text())
EXAMPLES = [
    "Date night Saturday in Indiranagar, 2 people, ₹2,500, stand-up comedy",
    "Friday night out in Koramangala for 4, ₹6,000, live music and North Indian food",
    "Quiet Sunday for 2 in Indiranagar under ₹1,800, Italian dinner, something sweet later",
]

st.set_page_config(page_title="Plan My Night", page_icon="🌙", layout="wide")
st.markdown(CSS, unsafe_allow_html=True)


def today_ist() -> dt.date:
    return dt.datetime.now(ZoneInfo("Asia/Kolkata")).date()


def run(req) -> None:
    with st.spinner("Checking events, tables, desserts and tomorrow's breakfast on Swiggy…"):
        try:
            st.session_state.result = asyncio.run(planner.run_plan(req, SETTINGS, BASKET, groq=optional_groq()))
            st.session_state.req = req
            st.session_state.is_sample = False
            st.session_state.pop("form_draft", None)
        except (Exception, asyncio.CancelledError) as e:  # session start / transport (cancel scope on 429)
            st.session_state.result = None
            st.error(planner.friendly_error(e))


def basket_lines(p: Plan) -> list[str]:
    b = p.basket
    out = []
    for label, cat in [("Yogurt", b.yogurt), *[("Fruit", f) for f in b.fruits], ("Dark chocolate", b.dark_chocolate)]:
        if cat.chosen:
            out.append(f"{label}: {cat.chosen.name} × {cat.chosen.quantity} · ₹{cat.chosen.unit_price * cat.chosen.quantity:,}")
        else:
            out.append(f"{label}: {cat.note or 'not in stock'}")
    if b.top_up_note:
        out.append(b.top_up_note)
    return out


def card(i: int, p: Plan) -> None:
    with st.container(border=True):
        st.markdown(f'<span class="rank">{"Best match" if i == 1 else f"Option {i}"}</span>', unsafe_allow_html=True)
        full = plan_title(p)
        title = full if len(full) <= 60 else full[:57].rstrip() + "…"
        st.markdown(f"#### Plan {i}: {title}")
        st.markdown(f'<div class="why">{escape(p.why)}</div>', unsafe_allow_html=True)
        st.markdown(timeline_html(p), unsafe_allow_html=True)
        st.markdown(stops_html(p), unsafe_allow_html=True)
        st.markdown(f"**₹{p.total:,}** of ₹{p.budget:,}")
        st.markdown(cost_bar_html(p), unsafe_allow_html=True)
        if p.flags:
            st.markdown(flags_html(p), unsafe_allow_html=True)
        with st.expander("Cost breakdown"):
            for c in p.costs:
                st.markdown(f"₹{c.amount:,}{' *(estimate)*' if c.estimate else ''} · {c.label}")
            st.caption("Dinner food and delivery fees are estimates until booking or checkout.")
        with st.expander("Breakfast basket"):
            for line in basket_lines(p):
                st.markdown(f"- {line}")
            st.caption("Powered by Instamart · ready to order at "
                       f"{p.basket.delivery_window.start.strftime('%I:%M %p').lstrip('0')}, not scheduled")


def show(res: PlanResult) -> None:
    req = st.session_state.get("req")
    if req is not None:
        st.markdown(pills_html(req), unsafe_allow_html=True)
    if st.session_state.get("is_sample"):
        st.caption("Sample night: recorded Swiggy data for Sun 20 Dec 2026, no live calls.")
    if res.no_plan:
        st.error(f"No plan fits: {res.no_plan.detail}")
    n = len(res.plans)
    cols = st.columns([1] * n + ([3 - n] if n < 3 else []) if n else [1])   # one plan gets two-thirds, not a sliver
    if n == 1:
        cols = st.columns([2, 1])
    for i, (col, p) in enumerate(zip(cols, res.plans), 1):
        with col:
            card(i, p)
    if n == 1:
        with cols[1]:
            st.markdown(HOW_IT_WORKS, unsafe_allow_html=True)
    if res.notes:
        with st.expander("What didn't work this time"):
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
        c1, c2, c3, c4 = st.columns(4)
        area = c1.selectbox("Area", names, index=names.index(hit[0]) if hit else 0, key="f_area")
        date = c2.date_input("Date", value=draft.date or today_ist(), key="f_date")
        party = c3.number_input("People", 1, 10, value=draft.party_size or 2, key="f_party")
        budget = c4.number_input("Budget (₹)", 0, 100000, value=draft.budget_inr or 0, step=100, key="f_budget")
        c5, c6, c7 = st.columns(3)
        vibe = c5.text_input("What kind of event?", ", ".join(draft.vibe), key="f_vibe")
        dinner = c6.text_input("Dinner preferences", ", ".join(draft.dinner_prefs), key="f_dinner")
        dessert = c7.text_input("Dessert preferences", ", ".join(draft.dessert_prefs), key="f_dessert")
        win = draft.time_window or TimeWindow()
        c8, c9, c10, c11, c12 = st.columns(5)
        start = c8.time_input("From", win.start, key="f_start")
        end = c9.time_input("Until", win.end, key="f_end")
        want_event = c10.checkbox("An event", draft.want_event, key="f_want_event")
        want_dinner = c11.checkbox("Dinner out", draft.want_dinner, key="f_want_dinner")
        want_dessert = c12.checkbox("Dessert at home", draft.want_dessert, key="f_want_dessert")
        if st.form_submit_button("Plan my night", key="f_submit", type="primary"):
            split = lambda s: [x.strip() for x in s.split(",") if x.strip()]  # noqa: E731
            d = intent.IntentDraft(area=area, date=date, party_size=int(party), budget_inr=int(budget), vibe=split(vibe),
                                   dinner_prefs=split(dinner), dessert_prefs=split(dessert),
                                   time_window=TimeWindow(start=start, end=end), want_event=want_event, want_dinner=want_dinner,
                                   want_dessert=want_dessert)
            req, probs = intent.validate_draft(d, st.session_state.get("sentence", ""), today_ist())
            if req is None:
                st.session_state.form_draft = (d, probs)
                st.rerun()
            else:
                run(req)


st.markdown('<div class="hero"><h1>🌙 Plan My Night</h1><p>An event, dinner nearby, dessert at home and '
            "tomorrow's breakfast, in one go, within your budget.</p></div>", unsafe_allow_html=True)
if os.environ.get("DEMO_MODE", "true").lower() != "false":
    st.info("Demo mode: Plan My Night only finds and prices options. Nothing is booked or ordered.")

st.text_input("Describe your evening", placeholder=EXAMPLES[0], key="sentence")
b1, b2, _ = st.columns([1, 1, 4])
go = b1.button("Plan my night", key="go", type="primary", use_container_width=True)
sample = b2.button("Try a sample night", key="sample", use_container_width=True)
st.caption("Try: " + " · ".join(f"“{e}”" for e in EXAMPLES[1:]) + ". The sample night uses recorded Swiggy data, "
           "no login needed.")

if go and not st.session_state.sentence.strip():   # nothing to read: straight to the form, no Groq request
    st.session_state.result = None
    st.session_state.form_draft = (intent.IntentDraft(), {})
elif go:
    req, draft, problems = asyncio.run(intent.parse_sentence(st.session_state.sentence, today_ist(), optional_groq(),
                                                             SETTINGS.get("groq_text_models", [])))
    st.session_state.result = None
    if req is None:
        st.session_state.form_draft = (draft, problems)
    else:
        run(req)
if sample:
    st.session_state.pop("form_draft", None)
    st.session_state.req, st.session_state.result = asyncio.run(demo.run_sample(SETTINGS, BASKET, groq=None))
    st.session_state.is_sample = True

if st.session_state.get("form_draft"):
    form(*st.session_state.form_draft)
if st.session_state.get("result"):
    show(st.session_state.result)

st.divider()
st.caption("Powered by Swiggy · Powered by Dineout · Powered by Instamart · Events from Swiggy Scenes. "
           "Prices, times and slots come from Swiggy's own results.")
