import pytest

from recipe_cart.evidence import Evidence
from recipe_cart.schemas import Ingredient
from recipe_cart.search import go_to_spins, search_all
from recipe_cart.swiggy.caller import InstamartCaller
from recipe_cart.swiggy.client import ToolNotAllowed
from recipe_cart.swiggy.session import resolve_address
from tests.fake_instamart import ADDRESS, FakeInstamart


def caller(fake, address=ADDRESS):
    return InstamartCaller(fake, Evidence("instamart"), address)


async def test_caller_injects_address_and_records_evidence():
    fake = FakeInstamart()
    c = caller(fake)
    data = await c.call("search_products", {"query": "banana"})
    assert data["products"]
    assert fake.calls == [("instamart", "search_products", {"query": "banana", "addressId": ADDRESS})]
    (rec,) = c.evidence.records
    assert rec.tool == "search_products" and "addressId" not in rec.args
    assert c.calls == 1


async def test_caller_turns_errors_into_notes_without_address():
    c = caller(FakeInstamart(fail={"banana"}))
    assert await c.call("search_products", {"query": "banana"}) is None
    assert len(c.notes) == 1 and "banana" in c.notes[0] and ADDRESS not in c.notes[0]


async def test_caller_stops_after_rate_limit():
    fake = FakeInstamart(rate_limit_after=1)
    c = caller(fake)
    assert await c.call("search_products", {"query": "banana"})
    assert await c.call("search_products", {"query": "apple"}) is None
    assert c.rate_limited
    assert await c.call("search_products", {"query": "yogurt"}) is None
    assert len(fake.calls) == 2  # third call never sent
    assert any("rate limit" in n.lower() for n in c.notes)


async def test_caller_refuses_write_tools():
    with pytest.raises(ToolNotAllowed):
        await caller(FakeInstamart()).call("update_cart", {})


async def test_resolve_address_uses_swiggy_default():
    fake = FakeInstamart()
    c = InstamartCaller(fake, Evidence("instamart"))
    choice = await resolve_address(c)
    assert choice.address_id == ADDRESS and not choice.needs_confirmation
    assert c.address_id == ADDRESS
    assert fake.calls[0] == ("instamart", "get_addresses", {})


async def test_resolve_address_flags_ambiguous_choice():
    fake = FakeInstamart(addresses={"addresses": [{"id": "a"}, {"id": "b"}],
                                    "resolution": {"defaultAddressId": "a",
                                                   "resolutionSource": "ranked_saved_address"}})
    choice = await resolve_address(InstamartCaller(fake, Evidence("instamart")))
    assert choice.address_id == "a" and choice.needs_confirmation


async def test_resolve_address_none_saved():
    fake = FakeInstamart(addresses={"addresses": []})
    choice = await resolve_address(InstamartCaller(fake, Evidence("instamart")))
    assert choice.address_id is None


async def test_search_all_one_call_per_ingredient_and_throttled():
    fake = FakeInstamart()
    items = [Ingredient(name=n, qty=1, unit="pcs") for n in ("banana", "apple", "yogurt", "banana")]
    out = await search_all(caller(fake), items, max_in_flight=2)
    assert set(out) == {"banana", "apple", "yogurt"}
    assert sum(1 for _, n, _ in fake.calls if n == "search_products") == 3


async def test_search_all_marks_failed_as_none():
    out = await search_all(caller(FakeInstamart(fail={"apple"})),
                           [Ingredient(name=n, qty=1, unit="pcs") for n in ("banana", "apple")])
    assert out["apple"] is None and out["banana"]


async def test_go_to_spins():
    spins = await go_to_spins(caller(FakeInstamart()))
    assert "B4APYWDWMY" in spins


async def test_go_to_failure_is_empty():
    assert await go_to_spins(caller(FakeInstamart(fail={"your_go_to_items"}))) == frozenset()


def test_rate_limit_detected_inside_exception_group():
    import httpx

    from recipe_cart.swiggy.caller import is_rate_limit
    req = httpx.Request("POST", "https://mcp.swiggy.com/im")
    err = httpx.HTTPStatusError("x", request=req, response=httpx.Response(429, request=req))
    assert is_rate_limit(BaseExceptionGroup("unhandled errors", [ValueError("a"), err]))
    assert not is_rate_limit(BaseExceptionGroup("unhandled errors", [ValueError("a")]))


async def test_cli_reports_rate_limit_at_connect(monkeypatch, capsys):
    import importlib.util
    from pathlib import Path

    import httpx
    spec = importlib.util.spec_from_file_location(
        "cart_cli", Path(__file__).resolve().parent.parent / "scripts" / "cart.py")
    cli = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cli)

    class Limited:
        def __init__(self, *a, **k): ...
        async def __aenter__(self):
            req = httpx.Request("POST", "https://mcp.swiggy.com/im")
            raise BaseExceptionGroup("unhandled errors", [httpx.HTTPStatusError(
                "429", request=req, response=httpx.Response(429, request=req))])
        async def __aexit__(self, *a): ...

    monkeypatch.setattr(cli, "SwiggyMCP", Limited)
    assert await cli.main(["poha for 2", "--no-groq"]) == 2
    assert "rate limit" in capsys.readouterr().out.lower()


def test_rate_limit_detected_in_exception_context_chain():
    import asyncio

    import httpx

    from recipe_cart.swiggy.caller import is_rate_limit
    req = httpx.Request("POST", "https://mcp.swiggy.com/im")
    limited = BaseExceptionGroup("unhandled errors", [httpx.HTTPStatusError(
        "429", request=req, response=httpx.Response(429, request=req))])
    outer = RuntimeError("Attempted to exit cancel scope in a different task")
    outer.__context__ = limited
    last = asyncio.CancelledError("Cancelled via cancel scope")
    last.__context__ = outer
    assert is_rate_limit(last)
    loop = RuntimeError("x"); loop.__context__ = loop     # cycles don't hang
    assert not is_rate_limit(loop)


async def test_rate_limit_watch_turns_startup_failure_into_rate_limited():
    import asyncio

    import httpx

    from recipe_cart.swiggy.caller import is_rate_limit
    from recipe_cart.swiggy.client import RateLimited, RateLimitWatch
    watch = RateLimitWatch()
    req = httpx.Request("POST", "https://mcp.swiggy.com/im")
    await watch.on_response(httpx.Response(200, request=req))
    assert watch.startup_error(asyncio.CancelledError()) is None      # not ours to explain
    await watch.on_response(httpx.Response(429, request=req))
    err = watch.startup_error(asyncio.CancelledError("Cancelled via cancel scope"))
    assert isinstance(err, RateLimited) and is_rate_limit(err)


async def test_caller_treats_cancellation_after_429_as_rate_limit():
    import asyncio

    from recipe_cart.swiggy.client import RateLimitWatch

    class Hidden429(FakeInstamart):
        def __init__(self):
            super().__init__()
            self.rate_watch = RateLimitWatch()

        async def call(self, server, name, args=None, **kw):
            self.calls.append((server, name, dict(args or {})))
            self.rate_watch.hit = True
            raise asyncio.CancelledError("Cancelled via cancel scope")

    c = caller(Hidden429())
    assert await c.call("search_products", {"query": "banana"}) is None
    assert c.rate_limited


async def test_caller_lets_real_cancellation_through():
    import asyncio

    import pytest

    class Cancelled(FakeInstamart):
        async def call(self, *a, **k):
            raise asyncio.CancelledError()

    with pytest.raises(asyncio.CancelledError):
        await caller(Cancelled()).call("search_products", {"query": "banana"})
