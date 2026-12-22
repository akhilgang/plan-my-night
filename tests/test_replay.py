from recipe_cart.pipeline import plan_cart
from recipe_cart.swiggy.replay import ReplayInstamart


async def test_replay_serves_recorded_searches():
    r = await plan_cart("x for 2", ReplayInstamart(), typed="banana 6 pcs\nyogurt 500 g")
    assert {l.ingredient.name for l in r.proposal.lines} == {"banana", "yogurt"}
    assert r.calls == 4


async def test_replay_unknown_query_is_empty_result():
    r = await plan_cart("x", ReplayInstamart(), typed="saffron 1 g")
    assert [i.name for i in r.proposal.missing] == ["saffron"]


async def test_replay_refuses_write_tools():
    import pytest
    with pytest.raises(PermissionError):
        await ReplayInstamart().call("instamart", "update_cart", {})


async def test_replay_context_manager():
    async with ReplayInstamart() as mcp:
        assert await mcp.call("instamart", "get_addresses", {})
