"""Sentence/form -> validated NightRequest. Validation is code; the LLM (if any) only drafts."""

from __future__ import annotations

import datetime as dt
import logging

from pydantic import BaseModel, ConfigDict, ValidationError

from core.areas import AREAS, resolve_area
from core.llm import LLMUnavailable
from core.schemas import NightRequest, TimeWindow

MAX_DAYS_AHEAD = 14


class IntentDraft(BaseModel):
    model_config = ConfigDict(extra="ignore")
    area: str | None = None
    date: dt.date | None = None
    party_size: int | None = None
    budget_inr: int | None = None
    time_window: TimeWindow | None = None
    vibe: list[str] = []
    dinner_prefs: list[str] = []
    dessert_prefs: list[str] = []
    want_event: bool = True
    want_dinner: bool = True
    want_dessert: bool = True


def validate_draft(draft: IntentDraft, raw: str, today: dt.date) -> tuple[NightRequest | None, dict[str, str]]:
    problems: dict[str, str] = {}
    area = resolve_area(draft.area or "")
    if area is None:
        problems["area"] = "unknown area" if draft.area else "missing"
    if draft.date is None:
        problems["date"] = "missing"
    elif not (today <= draft.date <= today + dt.timedelta(days=MAX_DAYS_AHEAD)):
        problems["date"] = f"must be between {today} and {today + dt.timedelta(days=MAX_DAYS_AHEAD)}"
    if draft.party_size is None:
        problems["party_size"] = "missing"
    elif not 1 <= draft.party_size <= 10:
        problems["party_size"] = "must be 1-10"
    if draft.budget_inr is None:
        problems["budget_inr"] = "missing"
    elif draft.budget_inr <= 0:
        problems["budget_inr"] = "must be more than 0"
    if problems:
        return None, problems
    name, lat, lng = area
    window = draft.time_window or TimeWindow()
    if window.end <= window.start:  # "9pm till 1am": same-day plans only, so run to the end of the day
        window = TimeWindow(start=window.start, end=dt.time(23, 59))
    return NightRequest(
        raw_prompt=raw, date=draft.date, area=name, area_lat=lat, area_lng=lng,
        party_size=draft.party_size, budget_inr=draft.budget_inr,
        time_window=window,
        vibe=draft.vibe, dinner_prefs=draft.dinner_prefs, dessert_prefs=draft.dessert_prefs,
        want_event=draft.want_event, want_dinner=draft.want_dinner, want_dessert=draft.want_dessert,
    ), {}


_SYSTEM = """You turn one sentence about an evening out in Bengaluru into JSON. Today is {today} ({weekday}).
Relative days ("Saturday", "tomorrow") mean the next occurrence, including today.
Known areas: {areas}. Use the user's words for the area; code matches spellings.
Return a JSON object with only the keys the user actually gave:
  area (string), date (YYYY-MM-DD), party_size (integer), budget_inr (integer, total for the evening),
  time_window ({{"start": "HH:MM", "end": "HH:MM"}}), vibe (list of event interests),
  dinner_prefs (list of cuisines or dining styles), dessert_prefs (list), want_event (bool), want_dinner (bool), want_dessert (bool).
Omit anything the user didn't say. Never guess a budget or party size."""


def _draft_from(data: dict) -> tuple[IntentDraft, dict[str, str]]:
    """Keep every field that validates on its own; the rest become problems for the form."""
    good, problems = {}, {}
    for k, v in data.items():
        if k not in IntentDraft.model_fields or v is None:
            continue
        try:
            IntentDraft.model_validate({k: v})
            good[k] = v
        except ValidationError:
            problems[k] = f"couldn't read {v!r}"
    return IntentDraft.model_validate(good), problems


async def parse_sentence(text: str, today: dt.date, client, models: list[str]
                         ) -> tuple[NightRequest | None, IntentDraft, dict[str, str]]:
    if client is None:
        return None, IntentDraft(), {"_": "llm_unavailable"}
    system = _SYSTEM.format(today=today.isoformat(), weekday=today.strftime("%A"), areas=", ".join(AREAS))
    try:
        data = await client.complete_json(models, system, text, max_tokens=1000)
    except LLMUnavailable as e:
        logging.getLogger(__name__).warning("sentence parsing unavailable: %s", e)
        return None, IntentDraft(), {"_": "llm_unavailable"}
    draft, bad = _draft_from(data)
    req, problems = validate_draft(draft, text, today)
    problems = {**problems, **bad}
    return (req if not problems else None), draft, problems
