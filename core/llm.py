"""LLM provider layer.

The agent loops are written against the Anthropic Messages shape:
    resp = await client.messages.create(model=..., system=..., tools=[{name, description, input_schema}],
                                        messages=[...], max_tokens=..., tool_choice=..., output_config=...)
    resp.content -> blocks with .type in {"text", "tool_use"}; resp.stop_reason; resp.usage.input_tokens/output_tokens

`GroqClient` implements that same surface on Groq's OpenAI-compatible Chat Completions API
(https://api.groq.com/openai/v1), so specialists and the baseline run unchanged on either provider.

Groq free tier: per-model RPM/RPD/TPM/TPD caps. On 429 we honour `retry-after` and wait.
"""

from __future__ import annotations

import asyncio
import copy
import json
import logging
import os
import time
from dataclasses import dataclass, field
from types import SimpleNamespace as NS
from typing import Any

import httpx

log = logging.getLogger(__name__)

GROQ_BASE = "https://api.groq.com/openai/v1"
OPENROUTER_BASE = "https://openrouter.ai/api/v1"


# ----------------------------------------------------------------------------- schema helpers


def inline_refs(schema: dict) -> dict:
    """Pydantic emits $defs/$ref; inline them so any OpenAI-compatible server accepts the schema."""
    schema = copy.deepcopy(schema)
    defs = schema.pop("$defs", {}) or schema.pop("definitions", {})

    def walk(o):
        if isinstance(o, dict):
            if "$ref" in o:
                name = o["$ref"].split("/")[-1]
                return walk(copy.deepcopy(defs[name]))
            return {k: walk(v) for k, v in o.items()}
        if isinstance(o, list):
            return [walk(v) for v in o]
        return o

    return walk(schema)


def to_openai_tools(tools: list[dict]) -> list[dict]:
    out = []
    for t in tools:
        params = inline_refs(t.get("input_schema") or {"type": "object", "properties": {}})
        params.setdefault("type", "object")
        params.setdefault("properties", {})
        out.append({"type": "function", "function": {
            "name": t["name"], "description": t.get("description") or "", "parameters": params}})
    return out


def _block(b: Any) -> dict:
    return b if isinstance(b, dict) else {k: getattr(b, k) for k in ("type", "text", "id", "name", "input") if hasattr(b, k)}


def to_openai_messages(system: str | None, messages: list[dict]) -> list[dict]:
    """Anthropic-style history -> OpenAI chat messages (tool_use/tool_result become tool_calls/tool)."""
    out: list[dict] = [{"role": "system", "content": system}] if system else []
    for m in messages:
        role, content = m["role"], m["content"]
        if isinstance(content, str):
            out.append({"role": role, "content": content})
            continue
        blocks = [_block(b) for b in content]
        if role == "assistant":
            text = "".join(b.get("text", "") for b in blocks if b.get("type") == "text")
            calls = [{"id": b["id"], "type": "function",
                      "function": {"name": b["name"], "arguments": json.dumps(b.get("input") or {})}}
                     for b in blocks if b.get("type") == "tool_use"]
            msg: dict = {"role": "assistant", "content": text or None}
            if calls:
                msg["tool_calls"] = calls
            out.append(msg)
        else:
            texts = []
            for b in blocks:
                if b.get("type") == "tool_result":
                    c = b.get("content")
                    c = c if isinstance(c, str) else json.dumps(c)
                    out.append({"role": "tool", "tool_call_id": b["tool_use_id"],
                                "content": ("ERROR: " + c) if b.get("is_error") else c})
                elif b.get("type") == "text":
                    texts.append(b["text"])
            if texts:
                out.append({"role": "user", "content": "\n".join(texts)})
    return out


def from_openai(resp: dict) -> NS:
    choice = resp["choices"][0]
    msg = choice.get("message") or {}
    blocks: list[NS] = []
    if msg.get("content"):
        blocks.append(NS(type="text", text=msg["content"]))
    for tc in msg.get("tool_calls") or []:
        raw = tc["function"].get("arguments") or "{}"
        try:
            args = json.loads(raw)
        except json.JSONDecodeError:
            args = {"__invalid_json__": raw[:500]}
        blocks.append(NS(type="tool_use", id=tc["id"], name=tc["function"]["name"], input=args))
    finish = choice.get("finish_reason")
    stop = {"tool_calls": "tool_use", "stop": "end_turn", "length": "max_tokens"}.get(finish, finish)
    u = resp.get("usage") or {}
    return NS(content=blocks, stop_reason=stop, model=resp.get("model"),
              usage=NS(input_tokens=u.get("prompt_tokens", 0), output_tokens=u.get("completion_tokens", 0),
                       cache_read_input_tokens=(u.get("prompt_tokens_details") or {}).get("cached_tokens", 0) or 0))


# ----------------------------------------------------------------------------- client


class RateLimited(RuntimeError):
    pass


class LLMUnavailable(RuntimeError):
    """No usable LLM answer (no key, every model limited, error, or non-JSON). Callers fall back to code."""


@dataclass
class GroqStats:
    requests: int = 0
    rate_limit_waits: int = 0
    waited_s: float = 0.0
    last_limits: dict = field(default_factory=dict)


class GroqClient:
    """Async, Anthropic-shaped facade over Groq chat completions."""

    label = "Groq"
    key_env = "GROQ_API_KEY"
    default_base = GROQ_BASE
    max_tokens_field = "max_completion_tokens"
    json_timeout_s = 15.0   # per model in complete_json: a hung provider must not stall a plan

    def __init__(self, api_key: str | None = None, *, base_url: str | None = None, max_wait_s: float = 90,
                 max_retries: int = 6, http: httpx.AsyncClient | None = None):
        key = api_key or os.environ.get(self.key_env)
        if not key:
            raise RuntimeError(f"{self.key_env} is not set (add it in the cloud environment's settings).")
        self._headers = {"Authorization": f"Bearer {key}"}
        self.base_url = base_url or self.default_base
        self.max_wait_s = max_wait_s
        self.max_retries = max_retries
        self.http = http or httpx.AsyncClient(timeout=httpx.Timeout(60, read=120))
        self.stats = GroqStats()
        self.messages = self  # so callers can use client.messages.create(...)

    async def create(self, *, model: str, messages: list[dict], system: str | None = None,
                     tools: list[dict] | None = None, max_tokens: int = 4096, tool_choice: dict | None = None,
                     output_config: dict | None = None, **_ignored) -> NS:
        body: dict[str, Any] = {"model": model, "messages": to_openai_messages(system, messages),
                                self.max_tokens_field: max_tokens}
        if tools:
            body["tools"] = to_openai_tools(tools)
            body["tool_choice"] = "auto" if not tool_choice or tool_choice.get("type") == "auto" else "required"
        effort = (output_config or {}).get("effort")
        if effort and "gpt-oss" in model:
            body["reasoning_effort"] = {"max": "high", "xhigh": "high"}.get(effort, effort)
        return from_openai(await self._post("/chat/completions", body))

    async def _post(self, path: str, body: dict) -> dict:
        for attempt in range(self.max_retries + 1):
            r = await self.http.post(self.base_url + path, json=body, headers=self._headers)
            self.stats.requests += 1
            self.stats.last_limits = {k: v for k, v in r.headers.items() if k.startswith("x-ratelimit")}
            if r.status_code == 429 or r.status_code >= 500:
                if attempt == self.max_retries:
                    break
                wait = _retry_after(r, attempt)
                if wait > self.max_wait_s:
                    raise RateLimited(f"{self.label} {r.status_code}: wait {wait:.0f}s exceeds cap; {r.text[:200]}")
                self.stats.rate_limit_waits += 1
                self.stats.waited_s += wait
                await asyncio.sleep(wait)
                continue
            if r.status_code >= 400:
                raise RuntimeError(f"{self.label} HTTP {r.status_code}: {r.text[:400]}")
            return r.json()
        raise RateLimited(f"{self.label} still failing after {self.max_retries} retries: HTTP {r.status_code} {r.text[:200]}")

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


class OpenRouterClient(GroqClient):
    """Same facade on OpenRouter's OpenAI-compatible API (https://openrouter.ai/api/v1)."""

    label = "OpenRouter"
    key_env = "OPENROUTER_API_KEY"
    default_base = OPENROUTER_BASE
    max_tokens_field = "max_tokens"


def _retry_after(r: httpx.Response, attempt: int) -> float:
    for h in ("retry-after", "x-ratelimit-reset-tokens", "x-ratelimit-reset-requests"):
        v = r.headers.get(h)
        if v:
            secs = _duration(v)
            if secs is not None:
                return secs + 0.5
    return min(2 ** attempt, 30)


def _duration(v: str) -> float | None:
    """'7.66s', '2m59.56s', '120ms', '3' -> seconds."""
    try:
        return float(v)
    except ValueError:
        pass
    total, num = 0.0, ""
    i = 0
    while i < len(v):
        c = v[i]
        if c.isdigit() or c == ".":
            num += c
        elif v.startswith("ms", i):
            total += float(num or 0) / 1000
            num = ""
            i += 1
        elif c in "hms":
            total += float(num or 0) * {"h": 3600, "m": 60, "s": 1}[c]
            num = ""
        else:
            return None
        i += 1
    return total


# ----------------------------------------------------------------------------- factory


def optional_groq() -> GroqClient | None:
    """The planner's text helper: None when no GROQ_API_KEY, so callers use their code fallback."""
    return GroqClient() if os.environ.get("GROQ_API_KEY") else None


def make_client(settings: dict):
    """settings.yaml -> client. provider: anthropic | groq | openrouter."""
    provider = settings.get("provider", "anthropic")
    if provider == "groq":
        return GroqClient()
    if provider == "openrouter":
        return OpenRouterClient()
    import anthropic
    return anthropic.AsyncAnthropic()


def model_for(settings: dict, role: str) -> str:
    provider = settings.get("provider", "anthropic")
    return settings[f"models_{provider}" if f"models_{provider}" in settings else "models"][role]
