"""Evidence: every Instamart tool result seen while building one cart, keyed by call id.

Prices, pack sizes and stock are read ONLY from here, so every number shown traces back to a call.
"""

from __future__ import annotations

import itertools
from dataclasses import dataclass, field
from typing import Any, Iterator


@dataclass
class Record:
    call_id: str
    server: str
    tool: str
    args: dict
    data: Any


@dataclass
class Evidence:
    server: str
    records: list[Record] = field(default_factory=list)
    _n: Iterator[int] = field(default_factory=lambda: itertools.count(1), repr=False)

    def add(self, tool: str, args: dict, data: Any) -> str:
        cid = f"{self.server}:{tool}#{next(self._n)}"
        self.records.append(Record(cid, self.server, tool, args, data))
        return cid

    def by_tool(self, *tools: str) -> Iterator[Record]:
        return (r for r in self.records if r.tool in tools)

    # ---------------------------------------------------------------- instamart

    def im_variation(self, spin_id: str) -> tuple[Record | None, dict, dict]:
        """(record, variation, parent product) from search_products / your_go_to_items."""
        for r in self.by_tool("search_products", "your_go_to_items"):
            d = r.data or {}
            for p in (d.get("products") or []) + (d.get("similarProducts") or []):
                for v in p.get("variations") or []:
                    if str(v.get("spinId")) == spin_id:
                        return r, v, p
        return None, {}, {}
