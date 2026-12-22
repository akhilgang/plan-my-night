"""Groq's free tier for small JSON text jobs (dish -> ingredient list). Never required: callers fall back to code.

One request per job, tried on each configured model in turn; 413/429/5xx, timeouts and non-JSON answers move to
the next model, and when every model fails the caller gets LLMUnavailable and uses its fallback.
"""

from __future__ import annotations

import asyncio
import json
import os
import time
from dataclasses import dataclass

import httpx

GROQ_BASE = "https://api.groq.com/openai/v1"


class LLMUnavailable(RuntimeError):
    """No usable answer from any model; use the code fallback."""


@dataclass
class GroqStats:
    requests: int = 0


class GroqClient:
    label = "Groq"
    key_env = "GROQ_API_KEY"
    max_tokens_field = "max_completion_tokens"
    json_timeout_s = 15.0   # per model: a hung provider must not stall a request

    def __init__(self, api_key: str | None = None, *, base_url: str | None = None, http: httpx.AsyncClient | None = None):
        key = api_key or os.environ.get(self.key_env)
        if not key:
            raise RuntimeError(f"{self.key_env} is not set (add it in the cloud environment's settings).")
        self._headers = {"Authorization": f"Bearer {key}"}
        self.base_url = base_url or GROQ_BASE
        self.http = http or httpx.AsyncClient(timeout=httpx.Timeout(30, read=60))
        self.stats = GroqStats()

    async def complete_json(self, models: list[str], system: str, user: str, max_tokens: int = 800) -> dict:
        """One plain JSON completion (no tools). Tries each model once; 413/429/5xx move to the next."""
        last = "no models"
        for model in models:
            body = {"model": model, self.max_tokens_field: max_tokens, "response_format": {"type": "json_object"},
                    "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
            try:
                r = await asyncio.wait_for(self.http.post(self.base_url + "/chat/completions", json=body,
                                                          headers=self._headers), self.json_timeout_s)
            except (httpx.HTTPError, asyncio.TimeoutError) as e:
                last = f"{model}: {type(e).__name__}"
                continue
            self.stats.requests += 1
            if r.status_code in (413, 429) or r.status_code >= 500:
                last = f"{model}: HTTP {r.status_code}"
                continue
            if r.status_code >= 400:
                raise LLMUnavailable(f"{self.label} HTTP {r.status_code}: {r.text[:200]}")
            try:
                choice = r.json()["choices"][0]
                out = json.loads(choice["message"]["content"] or "")
            except (ValueError, KeyError, IndexError, TypeError) as e:
                last = f"{model}: non-JSON ({type(e).__name__}, finish={locals().get('choice', {}).get('finish_reason')})"
                continue
            if not isinstance(out, dict):
                last = f"{model}: returned {type(out).__name__}, not an object"
                continue
            return out
        raise LLMUnavailable(f"{self.label}: every model unavailable ({last})")

    async def list_models(self) -> list[dict]:
        r = await self.http.get(self.base_url + "/models", headers=self._headers)
        r.raise_for_status()
        return r.json().get("data", [])

    async def probe_limits(self, model: str) -> dict:
        """One tiny request to read the account's rate-limit headers for a model."""
        t0 = time.perf_counter()
        r = await self.http.post(self.base_url + "/chat/completions", headers=self._headers, json={
            "model": model, "max_completion_tokens": 8, "messages": [{"role": "user", "content": "ok"}]})
        lim = {k.removeprefix("x-ratelimit-"): v for k, v in r.headers.items() if k.startswith("x-ratelimit")}
        return {"status": r.status_code, "latency_ms": round((time.perf_counter() - t0) * 1000), **lim,
                "error": None if r.status_code < 400 else r.text[:200]}

    async def aclose(self) -> None:
        await self.http.aclose()




def optional_groq() -> GroqClient | None:
    """None when no GROQ_API_KEY, so callers use their code fallback."""
    return GroqClient() if os.environ.get("GROQ_API_KEY") else None
