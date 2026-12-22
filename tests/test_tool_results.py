import json
from types import SimpleNamespace as NS

import pytest

from recipe_cart.swiggy.results import ToolError, read_tool_data


def res(structured=None, text=None, is_error=False, meta=None):
    content = [NS(type="text", text=text)] if text is not None else []
    return NS(structuredContent=structured, content=content, isError=is_error, meta=meta)


def test_prefers_structured():
    assert read_tool_data(res({"a": 1}, "prose")) == {"a": 1}


def test_envelope_fallback_merges_siblings():
    env = {"success": True, "data": {"events": [1]}, "latitude": 12.9, "message": "ok"}
    assert read_tool_data(res(None, json.dumps(env))) == {"latitude": 12.9, "events": [1]}


def test_error_envelope_raises_with_report_id():
    env = {"success": False, "error": {"message": "Slot gone", "reportId": "ERR-1"}}
    with pytest.raises(ToolError) as e:
        read_tool_data(res(env))
    assert str(e.value) == "Slot gone" and e.value.report_id == "ERR-1"


def test_is_error_plain_text():
    with pytest.raises(ToolError, match="boom"):
        read_tool_data(res(None, "boom", is_error=True))


def test_prose_only_is_not_data():
    with pytest.raises(ValueError):
        read_tool_data(res(None, "Found 3 restaurants"))


def test_meta_payload_merged_but_data_wins_and_ui_skipped():
    r = res({"restaurantId": "1", "date": "d"}, "prose",
            meta={"slots": [{"slotId": 1}], "date": "other", "ui": {"resourceUri": "ui://x"}})
    out = read_tool_data(r)
    assert out["slots"] == [{"slotId": 1}] and out["date"] == "d" and "ui" not in out
