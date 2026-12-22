"""JSONL tracer: one file per run under traces/<run_id>.jsonl (gitignored).

Per docs/operate/data-and-compliance: log only what debugging needs. Tool arguments are
scrubbed (IDs/addresses/coordinates hashed) and result bodies are NOT stored, only their
size and the error message if any.
"""

from __future__ import annotations

import contextvars
import hashlib
import json
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any

TRACE_DIR = Path(__file__).resolve().parent.parent / "traces"

# keys whose values identify the user, their location or their orders
SENSITIVE_KEYS = {
    "addressid", "selectedaddressid", "address", "addressline", "lat", "lng", "latitude", "longitude",
    "orderid", "paasid", "cartid", "cartkey", "transactionid", "phone", "mobile", "email", "name",
    "user_id", "userid", "intentapp", "bridgeurl", "upiintenturl", "flatno", "landmark",
}

_current_span: contextvars.ContextVar[str | None] = contextvars.ContextVar("span", default=None)


def _h(v: Any) -> str:
    return "h:" + hashlib.sha256(str(v).encode()).hexdigest()[:10]


def scrub(obj: Any) -> Any:
    if isinstance(obj, dict):
        return {k: (_h(v) if k.lower() in SENSITIVE_KEYS else scrub(v)) for k, v in obj.items()}
    if isinstance(obj, list):
        return [scrub(v) for v in obj]
    return obj


class Tracer:
    def __init__(self, run_id: str | None = None, enabled: bool = True):
        self.run_id = run_id or time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6]
        self.enabled = enabled
        self.path = TRACE_DIR / f"{self.run_id}.jsonl"

    def emit(self, kind: str, **fields: Any) -> None:
        if not self.enabled:
            return
        TRACE_DIR.mkdir(exist_ok=True)
        rec = {"ts": time.time(), "run_id": self.run_id, "kind": kind, "parent": _current_span.get(), **fields}
        with self.path.open("a") as f:
            f.write(json.dumps(rec, default=str) + "\n")

    @contextmanager
    def span(self, kind: str, **fields: Any):
        span_id = uuid.uuid4().hex[:12]
        token = _current_span.set(span_id)
        t0 = time.perf_counter()
        out: dict[str, Any] = {}
        try:
            yield out
        except Exception as e:
            out.setdefault("error", f"{type(e).__name__}: {e}")
            raise
        finally:
            _current_span.reset(token)
            self.emit(kind, span_id=span_id, latency_ms=round((time.perf_counter() - t0) * 1000, 1),
                      **fields, **out)


NULL_TRACER = Tracer(run_id="null", enabled=False)
