"""Sentence/form -> validated NightRequest. Validation is code; the LLM (if any) only drafts."""

from __future__ import annotations

import datetime as dt

from pydantic import BaseModel, ConfigDict

from core.areas import resolve_area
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
    return NightRequest(
        raw_prompt=raw, date=draft.date, area=name, area_lat=lat, area_lng=lng,
        party_size=draft.party_size, budget_inr=draft.budget_inr,
        time_window=draft.time_window or TimeWindow(),
        vibe=draft.vibe, dinner_prefs=draft.dinner_prefs, dessert_prefs=draft.dessert_prefs,
        want_dinner=draft.want_dinner, want_dessert=draft.want_dessert,
    ), {}
