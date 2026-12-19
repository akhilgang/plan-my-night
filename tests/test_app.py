"""Streamlit page via AppTest; Swiggy and Groq replaced by fakes."""

import datetime as dt

import pytest
from streamlit.testing.v1 import AppTest

from core import intent, planner
from core.intent import IntentDraft
from core.schemas import PlanResult
from tests.test_solver import event, req, solve

APP = str(__import__("pathlib").Path(__file__).resolve().parent.parent / "app" / "streamlit_app.py")


@pytest.fixture
def fakes(monkeypatch):
    calls = {}

    async def fake_parse(text, today, client, models):
        calls["parse"] = text
        if "vague" in text:
            return None, IntentDraft(area="indiranagar", party_size=2), {"budget_inr": "missing", "date": "missing"}
        return req(), IntentDraft(), {}

    async def fake_run(r, settings, basket, groq=None):
        calls["run"] = r
        res = solve(events=[event("a"), event("b", title="Jazz"), event("c", title="Open Mic")])
        for p in res.plans:
            p.why = f"Why {p.event.id}"
        return res
    monkeypatch.setattr(intent, "parse_sentence", fake_parse)
    monkeypatch.setattr(planner, "run_plan", fake_run)
    return calls


def text(at):
    return "\n".join(m.value for m in at.markdown) + "\n".join(c.value for c in at.caption)


def test_sentence_gives_three_cards(fakes):
    at = AppTest.from_file(APP, default_timeout=10).run()
    at.text_input(key="sentence").input("Date night Saturday in Indiranagar").run()
    at.button(key="go").click().run()
    assert not at.exception
    t = text(at)
    assert t.count("Why ") == 3 and "Comedy Night" in t and "Jazz" in t
    assert "Powered by Dineout" in t and "Powered by Swiggy" in t and "Powered by Instamart" in t
    assert "Tomorrow 8:00 AM" in t
    assert fakes["parse"] == "Date night Saturday in Indiranagar"


def test_parse_failure_shows_prefilled_form(fakes):
    at = AppTest.from_file(APP, default_timeout=10).run()
    at.text_input(key="sentence").input("something vague").run()
    at.button(key="go").click().run()
    assert at.selectbox(key="f_area").value == "Indiranagar"
    assert at.number_input(key="f_party").value == 2
    assert any("budget" in w.value.lower() for w in at.warning)
    at.number_input(key="f_budget").set_value(3000)
    at.date_input(key="f_date").set_value(dt.date.today() + dt.timedelta(days=1))
    at.button(key="f_submit").click().run()
    assert not at.exception and "run" in fakes and fakes["run"].budget_inr == 3000
    assert text(at).count("Why ") == 3


def test_no_plan_message(fakes, monkeypatch):
    from core.schemas import NoPlan

    async def none(*a, **k):
        return PlanResult(no_plan=NoPlan(reason="over_budget", detail="Even the cheapest event is over ₹500."))
    monkeypatch.setattr(planner, "run_plan", none)
    at = AppTest.from_file(APP, default_timeout=10).run()
    at.text_input(key="sentence").input("Date night").run()
    at.button(key="go").click().run()
    assert any("over ₹500" in e.value for e in at.error)


def test_demo_mode_banner(fakes):
    at = AppTest.from_file(APP, default_timeout=10).run()
    assert any("demo mode" in i.value.lower() for i in at.info)


def test_sample_night_runs_offline():
    at = AppTest.from_file(APP, default_timeout=20).run()
    at.button(key="sample").click().run()
    assert not at.exception
    t = text(at)
    assert "Powered by Instamart" in t and "Plan 1" in t


def test_cancelled_session_shows_friendly_error(fakes, monkeypatch):
    import asyncio

    async def cancelled(*a, **k):
        raise asyncio.CancelledError("Cancelled via cancel scope")
    monkeypatch.setattr(planner, "run_plan", cancelled)
    at = AppTest.from_file(APP, default_timeout=10).run()
    at.text_input(key="sentence").input("Date night Saturday in Indiranagar").run()
    at.button(key="go").click().run()
    assert not at.exception
    assert any("rate-limiting" in e.value for e in at.error)


def test_form_keeps_no_dinner_and_time_window(fakes, monkeypatch):
    from core.schemas import TimeWindow

    async def parse(text, today, client, models):
        return None, IntentDraft(area="Indiranagar", party_size=2, want_dinner=False,
                                 time_window=TimeWindow(start=dt.time(21), end=dt.time(23, 30))), {"budget_inr": "missing"}
    monkeypatch.setattr(intent, "parse_sentence", parse)
    at = AppTest.from_file(APP, default_timeout=10).run()
    at.text_input(key="sentence").input("just a show after 9pm, no dinner").run()
    at.button(key="go").click().run()
    assert at.checkbox(key="f_want_dinner").value is False and at.checkbox(key="f_want_dessert").value is True
    assert at.time_input(key="f_start").value == dt.time(21)
    at.number_input(key="f_budget").set_value(3000)
    at.date_input(key="f_date").set_value(dt.date.today() + dt.timedelta(days=1))
    at.button(key="f_submit").click().run()
    r = fakes["run"]
    assert not r.want_dinner and r.want_dessert
    assert (r.time_window.start, r.time_window.end) == (dt.time(21), dt.time(23, 30))


def test_empty_sentence_opens_form_without_groq(fakes):
    at = AppTest.from_file(APP, default_timeout=10).run()
    at.button(key="go").click().run()
    assert "parse" not in fakes and not at.exception
    assert at.selectbox(key="f_area") is not None and at.checkbox(key="f_want_event").value is True


def test_eventless_plan_card(fakes, monkeypatch):
    from tests.test_solver import at as t_at, table

    async def run(r, settings, basket, groq=None):
        res = solve(r=req(want_event=False), events=[], tables=[table(slots=(t_at(20),))])
        for p in res.plans:
            p.why = "Why dinner"
        return res
    monkeypatch.setattr(planner, "run_plan", run)
    at = AppTest.from_file(APP, default_timeout=10).run()
    at.text_input(key="sentence").input("just dinner in Indiranagar").run()
    at.button(key="go").click().run()
    assert not at.exception and "Dinner at Resto r1" in text(at)
