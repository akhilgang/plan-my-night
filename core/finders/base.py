"""Shared plumbing for the rule-based finders: injected args, evidence recording, keyword matching."""

from __future__ import annotations

import re
from typing import Any

from core.evidence import Evidence
from core.mcp_clients import ScopedClient
from core.schemas import NightRequest
from core.tool_results import ToolError

AREA_SERVERS = {"scenes", "dineout"}      # searched around the requested area's coordinates
ADDRESS_SERVERS = {"food", "instamart"}   # delivered to the user's default address (id never leaves code)


class Caller:
    """Calls one server's read tools (via ScopedClient), injects location, records every result."""

    def __init__(self, mcp, server: str, req: NightRequest, ctx: dict):
        self.scoped = ScopedClient(mcp, server)
        self.server = server
        self.req = req
        self.ctx = ctx
        self.evidence = Evidence(server)
        self.errors: list[str] = []
        self.calls = 0

    def _inject(self, args: dict) -> dict:
        args = {k: v for k, v in args.items() if v is not None}
        if self.server in AREA_SERVERS:
            args.update(latitude=self.req.area_lat, longitude=self.req.area_lng)
        elif self.ctx.get("address_id"):
            args["addressId"] = self.ctx["address_id"]
        return args

    async def call(self, tool: str, args: dict) -> Any | None:
        args = self._inject(args)
        self.calls += 1
        try:
            data = await self.scoped.call(tool, args)
        except ToolError as e:
            self.errors.append(f"{tool}: {e}")
            return None
        except Exception as e:  # transport / protocol: this finder degrades, the plan goes on
            self.errors.append(f"{tool}: {type(e).__name__}: {str(e)[:120]}")
            return None
        self.evidence.add(tool, args, data)
        return data


def _words(s: str) -> set[str]:
    return {w for w in re.split(r"[^a-z0-9]+", (s or "").lower()) if len(w) >= 3}


def keyword_score(text: str, wants: list[str]) -> float:
    """Share of the wanted words that appear in text (0..1)."""
    want = set().union(*(_words(w) for w in wants)) if wants else set()
    if not want:
        return 0.0
    return len(want & _words(text)) / len(want)
