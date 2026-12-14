"""Read Swiggy MCP tool results (docs: /builders/docs/build/read-tool-results).

Prefer `structuredContent`; fall back to the JSON envelope in the first text block
(Dineout/Scenes can omit structuredContent). Raise on any failure envelope.
"""

from __future__ import annotations

import json
from typing import Any


class ToolError(RuntimeError):
    """A tool-level failure (`isError` or `{success: false, error}`)."""

    def __init__(self, message: str, report_id: str | None = None):
        super().__init__(message)
        self.report_id = report_id


def _failed(payload: Any) -> bool:
    return isinstance(payload, dict) and payload.get("success") is False and payload.get("error") is not None


def read_tool_data(result: Any) -> Any:
    structured = getattr(result, "structuredContent", None)
    text = next(
        (b.text for b in (getattr(result, "content", None) or []) if getattr(b, "type", None) == "text"),
        None,
    )

    envelope = None
    if text:
        try:
            envelope = json.loads(text)
        except json.JSONDecodeError:
            pass  # prose summary — not machine-readable

    if getattr(result, "isError", False) or _failed(structured) or _failed(envelope):
        error = (structured or {}).get("error") if isinstance(structured, dict) else None
        error = error or ((envelope or {}).get("error") if isinstance(envelope, dict) else None)
        message = error.get("message") if isinstance(error, dict) else error
        report_id = error.get("reportId") if isinstance(error, dict) else None
        if report_id is None and isinstance(structured, dict):
            report_id = structured.get("reportId")
        raise ToolError(message or text or "Tool call failed", report_id)

    if structured:
        return structured

    if isinstance(envelope, dict):
        siblings = {k: v for k, v in envelope.items() if k not in ("success", "message", "data")}
        if "data" not in envelope:
            return siblings
        data = envelope["data"]
        return {**siblings, **data} if isinstance(data, dict) else data
    raise ValueError("Tool result has no machine-readable payload")
