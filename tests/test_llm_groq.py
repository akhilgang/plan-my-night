"""Groq JSON helper: one attempt per model, fallbacks, timeout, optional client."""

import json

import httpx
import pytest

from recipe_cart import llm


def chat(content=None, calls=(), finish="stop"):
    return {"model": "openai/gpt-oss-120b", "usage": {"prompt_tokens": 50, "completion_tokens": 5},
            "choices": [{"finish_reason": finish, "message": {"content": content, "tool_calls": [
                {"id": f"t{i}", "type": "function", "function": {"name": n, "arguments": json.dumps(a)}}
                for i, (n, a) in enumerate(calls)] or None}}]}


def mock_client(replies, seen):
    replies = list(replies)

    def handler(req: httpx.Request):
        seen.append(json.loads(req.content))
        status, body, headers = replies.pop(0)
        return httpx.Response(status, json=body, headers=headers)

    return llm.GroqClient(api_key="test", http=httpx.AsyncClient(transport=httpx.MockTransport(handler)))


async def test_complete_json_falls_back_on_429():
    seen = []
    c = mock_client([(429, {"error": {"message": "rate"}}, {"retry-after": "999"}),
                     (200, chat('{"a": 1}'), {})], seen)
    out = await c.complete_json(["m1", "m2"], "sys", "user")
    assert out == {"a": 1}
    assert [b["model"] for b in seen] == ["m1", "m2"]
    assert seen[1]["response_format"] == {"type": "json_object"}
    assert "tools" not in seen[1]


async def test_complete_json_falls_back_on_413():
    seen = []
    c = mock_client([(413, {"error": {"message": "too large"}}, {}), (200, chat('{"b": 2}'), {})], seen)
    assert await c.complete_json(["m1", "m2"], "s", "u") == {"b": 2}


async def test_complete_json_bad_json_raises():
    c = mock_client([(200, chat("not json"), {})], [])
    with pytest.raises(llm.LLMUnavailable):
        await c.complete_json(["m1"], "s", "u")


async def test_complete_json_all_models_limited_raises():
    c = mock_client([(429, {}, {}), (500, {}, {})], [])
    with pytest.raises(llm.LLMUnavailable):
        await c.complete_json(["m1", "m2"], "s", "u")


def test_optional_groq_none_without_key(monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    assert llm.optional_groq() is None
    monkeypatch.setenv("GROQ_API_KEY", "x")
    assert isinstance(llm.optional_groq(), llm.GroqClient)


async def test_complete_json_bad_json_moves_to_next_model():
    c = mock_client([(200, chat(""), {}), (200, chat('{"c": 3}'), {})], [])
    assert await c.complete_json(["m1", "m2"], "s", "u") == {"c": 3}


async def test_complete_json_times_out_a_hung_model():
    import asyncio as _a
    calls = []

    async def handler(req):
        calls.append(json.loads(req.content)["model"])
        if len(calls) == 1:
            await _a.sleep(5)
        return httpx.Response(200, json=chat('{"ok": 1}'))
    c = llm.GroqClient(api_key="t", http=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    c.json_timeout_s = 0.05
    assert await c.complete_json(["slow", "fast"], "s", "u") == {"ok": 1}
    assert calls == ["slow", "fast"]
