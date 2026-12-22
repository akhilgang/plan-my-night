"""List the Groq models your account can use and read each chat model's free-tier limits.

    uv run python scripts/groq_models.py

Sends one tiny request (~10 tokens) per chat model to read the x-ratelimit-* headers:
requests/day (limit-requests) and tokens/minute (limit-tokens) as Groq reports them for YOUR account.
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dotenv import load_dotenv  # noqa: E402

load_dotenv()

from recipe_cart.llm import GroqClient  # noqa: E402

NOT_CHAT = ("whisper", "orpheus", "prompt-guard", "safeguard", "tts", "distil")


async def main() -> int:
    c = GroqClient()
    models = sorted(await c.list_models(), key=lambda m: m["id"])
    print(f"{len(models)} models visible to this key\n")
    print(f"{'model':<46} {'ctx':>7} {'status':>6} {'req/day':>8} {'tok/min':>8}  note")
    for m in models:
        mid = m["id"]
        ctx = m.get("context_window") or ""
        if any(x in mid for x in NOT_CHAT) or m.get("active") is False:
            print(f"{mid:<46} {ctx!s:>7} {'-':>6} {'-':>8} {'-':>8}  not a chat model / inactive")
            continue
        p = await c.probe_limits(mid)
        print(f"{mid:<46} {ctx!s:>7} {p['status']:>6} {p.get('limit-requests', '?'):>8} "
              f"{p.get('limit-tokens', '?'):>8}  {p['error'] or ''}")
    await c.aclose()
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
