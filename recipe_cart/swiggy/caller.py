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


def is_rate_limit(e: BaseException, _seen: set[int] | None = None) -> bool:
    """True if a 429 is anywhere in e: exception groups and the __cause__/__context__ chain
    (the MCP client re-raises a cancel-scope error with the 429 as its context)."""
    seen = _seen if _seen is not None else set()
    if e is None or id(e) in seen:
        return False
    seen.add(id(e))
    if isinstance(e, BaseExceptionGroup) and any(is_rate_limit(x, seen) for x in e.exceptions):
        return True
    status = getattr(getattr(e, "response", None), "status_code", None)
    text = str(e).lower()
    if status == 429 or "429" in text or "rate limit" in text or "too many requests" in text:
        return True
    return is_rate_limit(e.__cause__, seen) or is_rate_limit(e.__context__, seen)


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
        except BaseException as e:  # a 429 hit inside the MCP library surfaces as a cancellation
            watch = getattr(self.mcp, "rate_watch", None)
            if not (watch and watch.hit) or isinstance(e, (KeyboardInterrupt, SystemExit)):
                raise
            self.rate_limited = True
            self.notes.append(f"Swiggy rate limit hit at {tool}; stopped making calls")
            return None
        self.evidence.add(tool, args, data)
        return data
