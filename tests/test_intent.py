import datetime as dt

from core.areas import resolve_area
from core.intent import IntentDraft, validate_draft

TODAY = dt.date(2026, 12, 18)


def test_resolve_area_aliases_and_case():
    assert resolve_area(" indira nagar ")[0] == "Indiranagar"
    assert resolve_area("HSR")[0] == "HSR Layout"
    assert resolve_area("koramangala") == ("Koramangala", 12.9352, 77.6245)
    assert resolve_area("Atlantis") is None
    assert resolve_area("") is None


def test_validate_draft_ok():
    req, problems = validate_draft(IntentDraft(area="Koramangala", date=dt.date(2026, 12, 19), party_size=2,
                                               budget_inr=2500, vibe=["comedy"]), "raw", TODAY)
    assert problems == {}
    assert req.area == "Koramangala" and req.area_lat == 12.9352 and req.raw_prompt == "raw"
    assert req.vibe == ["comedy"] and req.want_dinner and req.want_dessert


def test_validate_draft_reports_each_problem():
    req, problems = validate_draft(IntentDraft(area="Atlantis", date=dt.date(2027, 3, 1), party_size=None,
                                               budget_inr=0), "", TODAY)
    assert req is None
    assert set(problems) == {"area", "date", "party_size", "budget_inr"}


def test_validate_draft_date_window_edges():
    ok = dict(area="HSR", party_size=2, budget_inr=1000)
    assert validate_draft(IntentDraft(date=TODAY, **ok), "", TODAY)[1] == {}
    assert validate_draft(IntentDraft(date=TODAY + dt.timedelta(days=14), **ok), "", TODAY)[1] == {}
    assert "date" in validate_draft(IntentDraft(date=TODAY - dt.timedelta(days=1), **ok), "", TODAY)[1]
    assert "party_size" in validate_draft(IntentDraft(date=TODAY, area="HSR", party_size=11, budget_inr=1), "", TODAY)[1]


# ----------------------------------------------------------------------------- parse_sentence (Groq, mocked)

import json  # noqa: E402

import httpx  # noqa: E402

from core import llm  # noqa: E402
from core.intent import parse_sentence  # noqa: E402

MODELS = ["m1"]


def groq_returning(payload, seen=None):
    def handler(req):
        if seen is not None:
            seen.append(json.loads(req.content))
        return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(payload)}}],
                                         "usage": {"prompt_tokens": 1, "completion_tokens": 1}})
    return llm.GroqClient(api_key="t", http=httpx.AsyncClient(transport=httpx.MockTransport(handler)))


async def test_parse_sentence_valid():
    seen = []
    c = groq_returning({"area": "indiranagar", "date": "2026-12-19", "party_size": 2, "budget_inr": 2500,
                        "vibe": ["stand-up comedy"], "surprise": "ignored"}, seen)
    req, draft, problems = await parse_sentence("Date night Saturday...", TODAY, c, MODELS)
    assert problems == {}
    assert req.area == "Indiranagar" and req.vibe == ["stand-up comedy"] and req.raw_prompt == "Date night Saturday..."
    sys_prompt = seen[0]["messages"][0]["content"]
    assert "2026-12-18" in sys_prompt and "Friday" in sys_prompt and "HSR Layout" in sys_prompt


async def test_parse_sentence_partial_prefills_form():
    c = groq_returning({"area": "indiranagar", "date": "2026-12-19", "party_size": 2})
    req, draft, problems = await parse_sentence("x", TODAY, c, MODELS)
    assert req is None and draft.area == "indiranagar" and draft.party_size == 2
    assert set(problems) == {"budget_inr"}


async def test_parse_sentence_bad_types_become_problems():
    c = groq_returning({"area": "HSR", "date": "next saturday", "party_size": "two", "budget_inr": 900})
    req, draft, problems = await parse_sentence("x", TODAY, c, MODELS)
    assert req is None and draft.area == "HSR" and draft.budget_inr == 900
    assert {"date", "party_size"} <= set(problems)


async def test_parse_sentence_no_client():
    req, draft, problems = await parse_sentence("x", TODAY, None, MODELS)
    assert req is None and draft == IntentDraft() and problems == {"_": "llm_unavailable"}


def test_window_past_midnight_ends_at_end_of_day():
    import datetime as _dt
    from core.schemas import TimeWindow
    today = _dt.date(2026, 12, 18)
    d = IntentDraft(area="Indiranagar", date=today, party_size=2, budget_inr=2000,
                    time_window=TimeWindow(start=_dt.time(21), end=_dt.time(1)))
    r, problems = validate_draft(d, "9pm till 1am", today)
    assert problems == {} and r.time_window.start == _dt.time(21) and r.time_window.end == _dt.time(23, 59)


def test_want_event_flows_into_request():
    import datetime as _dt
    today = _dt.date(2026, 12, 18)
    d = IntentDraft(area="Indiranagar", date=today, party_size=2, budget_inr=2000, want_event=False)
    r, _ = validate_draft(d, "just dinner", today)
    assert r.want_event is False
