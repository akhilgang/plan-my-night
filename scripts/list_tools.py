"""Connect to all 4 Swiggy MCP servers, dump the live tool list, diff it against the registry.

    uv run python scripts/list_tools.py

Writes docs/tools_snapshot.json (tool names, descriptions, input schemas — no user data).
Exit code 1 if the live list and recipe_cart/swiggy/registry.py disagree.
"""

from __future__ import annotations

import asyncio
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv  # noqa: E402

load_dotenv()

from recipe_cart.swiggy import registry as reg  # noqa: E402
from recipe_cart.swiggy.client import SwiggyMCP  # noqa: E402
from recipe_cart.tracer import Tracer  # noqa: E402


async def main() -> int:
    tracer = Tracer(run_id="list-tools-" + time.strftime("%Y%m%d-%H%M%S"))
    snapshot: dict = {"captured_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "servers": {}}
    problems: list[str] = []

    async with SwiggyMCP(servers=reg.SERVERS, tracer=tracer) as mcp:
        for s in reg.SERVERS:
            tools = await mcp.list_tools(s)
            info = mcp.server_info[s]
            snapshot["servers"][s] = {
                "endpoint": f"https://mcp.swiggy.com{'/im' if s == 'instamart' else '/' + s}",
                "server_info": {"name": info.name, "version": info.version},
                "count": len(tools),
                "tools": [
                    {
                        "name": t.name,
                        "access": (spec.access if (spec := reg.get(s, t.name)) else "UNCLASSIFIED"),
                        "role": spec.role if spec else "UNCLASSIFIED",
                        "description": t.description,
                        "inputSchema": t.inputSchema,
                        "annotations": t.annotations.model_dump(exclude_none=True) if t.annotations else None,
                    }
                    for t in tools
                ],
            }
            live = {t.name for t in tools}
            known = {t.name for t in reg.tools_for(s)}
            for n in sorted(live - known):
                problems.append(f"{s}: live tool '{n}' is not in the registry (treated as WRITE)")
            for n in sorted(known - live):
                problems.append(f"{s}: registry tool '{n}' is not in the live list")

    out = ROOT / "docs" / "tools_snapshot.json"
    out.write_text(json.dumps(snapshot, indent=2, ensure_ascii=False))

    total = 0
    print(f"{'server':<10} {'live':>4} {'read':>4} {'write':>5}  tools")
    for s, d in snapshot["servers"].items():
        total += d["count"]
        r = sum(t["access"] == "read" for t in d["tools"])
        w = d["count"] - r
        print(f"{s:<10} {d['count']:>4} {r:>4} {w:>5}  ({d['server_info']['name']} {d['server_info']['version']})")
        for t in d["tools"]:
            print(f"    {t['access']:<5} {t['role']:<10} {t['name']}")
    print(f"TOTAL {total} tools  -> {out.relative_to(ROOT)}")
    for p in problems:
        print("MISMATCH:", p)
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
