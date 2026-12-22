"""One MCP session per Swiggy server, sharing one OAuth token store.

Docs-driven behaviour:
- Streamable HTTP, stateless JSON mode; endpoints /food /im /dineout /scenes.
- Connect to servers sequentially, not in parallel; keep one session per server.
- Backoff with jitter on transient errors (500ms doubling to 8s, max 5 retries).
- Never auto-retry order placement (not de-duplicated server-side).
- Write tools can only be called through a gate-scoped client.
"""

from __future__ import annotations

import asyncio
import json
import random
import time
from contextlib import AsyncExitStack
from typing import Any

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from mcp.shared.exceptions import McpError

from recipe_cart.swiggy import registry as reg
from recipe_cart.swiggy.auth import SwiggyAuth, TokenStore, base_url
from recipe_cart.swiggy.results import read_tool_data
from recipe_cart.tracer import NULL_TRACER, Tracer, scrub

PATHS: dict[str, str] = {"food": "/food", "instamart": "/im", "dineout": "/dineout", "scenes": "/scenes"}

RETRYABLE_RPC = {-32000, -32603}  # too-many-requests / internal


class RateLimited(RuntimeError):
    """Swiggy answered 429 (too many requests); the limit is account-wide."""


class RateLimitWatch:
    """Notes any 429 on the client's own HTTP traffic. The MCP library hits it in a background
    task and only a bare cancellation reaches the caller, so we can't see it any other way."""

    def __init__(self) -> None:
        self.hit = False

    async def on_response(self, response: httpx.Response) -> None:
        if response.status_code == 429:
            self.hit = True

    def startup_error(self, exc: BaseException) -> RateLimited | None:
        return RateLimited("Swiggy rate limit (429) on this account") if self.hit else None


class ToolNotAllowed(PermissionError):
    pass


class TTLCache:
    def __init__(self, ttl_s: float = 300):
        self.ttl = ttl_s
        self._d: dict[str, tuple[float, Any]] = {}

    def get(self, key: str) -> Any | None:
        hit = self._d.get(key)
        if hit and time.monotonic() - hit[0] < self.ttl:
            return hit[1]
        return None

    def put(self, key: str, value: Any) -> None:
        self._d[key] = (time.monotonic(), value)


class SwiggyMCP:
    """Async context manager holding a session per server."""

    def __init__(self, servers: tuple[str, ...] = ("instamart",), tracer: Tracer = NULL_TRACER,
                 timeout_s: float = 30, cache_ttl_s: float = 300, token_store=None):
        self.servers = servers
        self.tracer = tracer
        self.timeout_s = timeout_s
        self.cache = TTLCache(cache_ttl_s)
        self.sessions: dict[str, ClientSession] = {}
        self.server_info: dict[str, Any] = {}
        self._stack = AsyncExitStack()
        self.rate_watch = RateLimitWatch()
        self.token_store = token_store

    async def __aenter__(self) -> "SwiggyMCP":
        try:
            return await self._open()
        except BaseException as e:  # noqa: BLE001 - a 429 at startup arrives as a bare cancellation
            limited = self.rate_watch.startup_error(e)
            if limited is None:
                raise
            try:
                await self._stack.aclose()
            except BaseException:  # noqa: BLE001 - the library's teardown is already broken here
                pass
            raise limited from None

    async def _open(self) -> "SwiggyMCP":
        auth = SwiggyAuth(self.token_store or TokenStore())
        for s in self.servers:  # sequential on purpose (docs: rate-limits)
            http = await self._stack.enter_async_context(
                httpx.AsyncClient(auth=auth, timeout=httpx.Timeout(self.timeout_s, read=60),
                                  event_hooks={"response": [self.rate_watch.on_response]})
            )
            read, write, _ = await self._stack.enter_async_context(
                streamable_http_client(base_url() + PATHS[s], http_client=http)
            )
            session = await self._stack.enter_async_context(ClientSession(read, write))
            with self.tracer.span("mcp.initialize", server=s):
                init = await session.initialize()
            self.server_info[s] = init.serverInfo
            self.sessions[s] = session
        return self

    async def __aexit__(self, *exc) -> None:
        await self._stack.aclose()

    async def list_tools(self, server: str):
        out, cursor = [], None
        while True:
            page = await self.sessions[server].list_tools(cursor=cursor) if cursor else \
                await self.sessions[server].list_tools()
            out.extend(page.tools)
            cursor = getattr(page, "nextCursor", None)
            if not cursor:
                return out

    async def call(self, server: str, name: str, args: dict | None = None, *, allow_write: bool = False,
                   use_cache: bool = True) -> Any:
        """Call a tool and return its machine-readable data (see recipe_cart.swiggy.results)."""
        args = args or {}
        write = reg.is_write(server, name)  # type: ignore[arg-type]
        if write and not allow_write:
            raise ToolNotAllowed(f"{server}.{name} is a write tool; only the Action gate may call it")

        key = f"{server}:{name}:{json.dumps(args, sort_keys=True)}"
        if use_cache and not write and (hit := self.cache.get(key)) is not None:
            self.tracer.emit("mcp.cache_hit", server=server, tool=name)
            return hit

        max_retries = 0 if name in reg.NON_IDEMPOTENT else 5
        attempt = 0
        while True:
            try:
                with self.tracer.span("mcp.tool_call", server=server, tool=name, args=scrub(args),
                                      attempt=attempt) as span:
                    result = await self.sessions[server].call_tool(name, args)
                    span["is_error"] = bool(result.isError)
                    span["bytes"] = sum(len(getattr(b, "text", "") or "") for b in result.content or [])
                    data = read_tool_data(result)
                break
            except McpError as e:
                if e.error.code not in RETRYABLE_RPC or attempt >= max_retries:
                    raise
            except (httpx.TransportError, httpx.HTTPStatusError) as e:
                status = getattr(getattr(e, "response", None), "status_code", 0)
                if (status and status < 500 and status != 429) or attempt >= max_retries:
                    raise
            attempt += 1
            delay = min(0.5 * 2 ** (attempt - 1), 8.0) * (0.5 + random.random() / 2)
            await asyncio.sleep(delay)

        if not write:
            self.cache.put(key, data)
        return data


class ScopedClient:
    """What a specialist holds: one server, an explicit tool allowlist, never write tools."""

    def __init__(self, mcp: SwiggyMCP, server: str, allowed: frozenset[str] | None = None):
        self.mcp = mcp
        self.server = server
        self.allowed = allowed if allowed is not None else reg.specialist_tool_names(server)  # type: ignore[arg-type]
        assert not any(reg.is_write(server, n) for n in self.allowed), "specialists never get write tools"  # type: ignore[arg-type]

    async def call(self, name: str, args: dict | None = None) -> Any:
        if name not in self.allowed:
            raise ToolNotAllowed(f"{self.server}.{name} is not in this agent's toolset")
        return await self.mcp.call(self.server, name, args)
