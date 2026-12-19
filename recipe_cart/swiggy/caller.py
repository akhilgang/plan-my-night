"""The only way Recipe Cart talks to Instamart.

- read tools only (the registry's specialist set; write tools raise ToolNotAllowed)
- injects the delivery address, which never leaves this object (not in notes or evidence)
- records every result as evidence
- turns failures into notes; after a rate-limit error it sends nothing more
"""
from __future__ import annotations

from typing import Any

from recipe_cart.evidence import Evidence
from recipe_cart.swiggy import registry as reg
from recipe_cart.swiggy.client import ToolNotAllowed

SERVER = "instamart"


def is_rate_limit(e: BaseException) -> bool:
    if isinstance(e, BaseExceptionGroup):
        return any(is_rate_limit(x) for x in e.exceptions)
    status = getattr(getattr(e, "response", None), "status_code", None)
    text = str(e).lower()
    return status == 429 or "429" in text or "rate limit" in text or "too many requests" in text


class InstamartCaller:
    def __init__(self, mcp, evidence: Evidence | None = None, address_id: str | None = None):
        self.mcp = mcp
        self.evidence = evidence or Evidence(SERVER)
        self.address_id = address_id
        self.allowed = reg.specialist_tool_names(SERVER)
        self.notes: list[str] = []
        self.calls = 0
        self.rate_limited = False

    async def call(self, tool: str, args: dict | None = None) -> Any | None:
        if tool not in self.allowed:
            raise ToolNotAllowed(f"{SERVER}.{tool} is not a read tool Recipe Cart may use")
        if self.rate_limited:
            return None
        args = dict(args or {})
        sent = {**args, "addressId": self.address_id} if self.address_id and tool != "get_addresses" else args
        self.calls += 1
        try:
            data = await self.mcp.call(SERVER, tool, sent)
        except Exception as e:  # noqa: BLE001 - every failure becomes a note
            what = f"{tool}({args.get('query')})" if args.get("query") else tool
            if is_rate_limit(e):
                self.rate_limited = True
                self.notes.append(f"Swiggy rate limit hit at {what}; stopped making calls")
            else:
                self.notes.append(f"{what} failed: {type(e).__name__}: {str(e)[:120]}")
            return None
        self.evidence.add(tool, args, data)
        return data
