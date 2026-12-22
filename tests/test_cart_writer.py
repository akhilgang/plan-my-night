import pytest

from recipe_cart.packs import parse_pack
from recipe_cart.schemas import CartLine, Ingredient, ProductOption
from recipe_cart.swiggy.cart_writer import CartItem, CartWriter, plan_add, read_cart_items
from recipe_cart.swiggy.caller import InstamartCaller
from recipe_cart.swiggy.client import ToolNotAllowed
from tests.fake_instamart import ADDRESS, FakeInstamart



def line(spin, name, packs, max_q=5, sku=None):
    o = ProductOption(spin_id=spin, name=name, brand="", pack_text="1 kg", pack=parse_pack("1 kg"), price=50,
                      mrp=60, rating=None, max_quantity=max_q, in_stock=True, sku_id=sku or f"sku-{spin}")
    return CartLine(ingredient=Ingredient(name=name.lower(), qty=1000, unit="g"), product=o, packs=packs,
                    line_total=50 * packs)


# ---- reading whatever shape get_cart returns ----

def test_read_cart_items_finds_items_wherever_they_are():
    data = {"cart": {"stores": [{"items": [
        {"spinId": "A", "skuId": "a1", "displayName": "Onion", "quantity": 2},
        {"spinId": "B", "itemName": "Milk", "cartQuantity": 1}]}], "bill": {"total": 99}}}
    assert read_cart_items(data) == [CartItem("A", "a1", "Onion", 2), CartItem("B", None, "Milk", 1)]
    assert read_cart_items({"cart": {"items": []}}) == []
    assert read_cart_items(None) == []


# ---- merging the recipe into the cart ----

def test_plan_on_an_empty_cart_adds_every_line():
    plan = plan_add([], [line("A", "Onion", 1), line("B", "Tomato", 2)])
    assert [(i.spin_id, i.quantity) for i in plan.final] == [("A", 1), ("B", 2)]
    assert [(c.name, c.before, c.after) for c in plan.changes] == [("Onion", 0, 1), ("Tomato", 0, 2)]
    assert not plan.kept


def test_plan_keeps_what_is_already_in_the_cart_and_adds_to_matching_items():
    current = [CartItem("Z", "z1", "Shampoo", 1), CartItem("A", "a1", "Onion", 1)]
    plan = plan_add(current, [line("A", "Onion", 2)])
    assert {i.spin_id: i.quantity for i in plan.final} == {"Z": 1, "A": 3}
    assert [i.name for i in plan.kept] == ["Shampoo"]
    assert [(c.name, c.before, c.after) for c in plan.changes] == [("Onion", 1, 3)]


def test_plan_caps_at_swiggys_per_order_limit_and_says_so():
    plan = plan_add([CartItem("A", "a1", "Onion", 2)], [line("A", "Onion", 2, max_q=3)])
    assert {i.spin_id: i.quantity for i in plan.final} == {"A": 3}
    assert plan.changes[0].capped


# ---- writing ----

async def started(fake):
    w = CartWriter(fake)
    assert await w.start()
    return w


async def test_apply_writes_the_whole_merged_cart_then_checks_it():
    fake = FakeInstamart(cart=[{"spinId": "Z", "skuId": "z1", "displayName": "Shampoo", "quantity": 1}])
    w = await started(fake)
    plan = plan_add(await w.read(), [line("A", "Onion", 2)])
    done = await w.apply(plan)
    assert done.ok and done.problems == []
    (sent,) = fake.writes
    assert sent["selectedAddressId"] == ADDRESS
    assert sorted((i["spinId"], i["quantity"]) for i in sent["items"]) == [("A", 2), ("Z", 1)]
    assert [n for _, n, _ in fake.calls] == ["get_addresses", "get_cart", "get_cart", "update_cart", "get_cart"]
    assert ADDRESS not in " ".join(done.notes + w.notes)


async def test_apply_stops_if_the_cart_changed_after_review():
    fake = FakeInstamart()
    w = await started(fake)
    plan = plan_add(await w.read(), [line("A", "Onion", 1)])
    fake.cart.append({"spinId": "N", "quantity": 1})           # changed in the Swiggy app meanwhile
    done = await w.apply(plan)
    assert not done.ok and fake.writes == []
    assert "changed" in done.notes[0]


async def test_rate_limit_before_the_write_leaves_the_cart_alone():
    fake = FakeInstamart(rate_limit_after=3)                    # address, read for review, re-read... 429
    w = await started(fake)
    plan = plan_add(await w.read(), [line("A", "Onion", 1)])
    done = await w.apply(plan)
    assert not done.ok and fake.writes == []
    assert "not changed" in done.notes[-1]


async def test_rate_limit_after_the_write_says_it_could_not_confirm():
    fake = FakeInstamart(rate_limit_after=4)                    # ... update_cart ok, check 429
    w = await started(fake)
    done = await w.apply(plan_add(await w.read(), [line("A", "Onion", 1)]))
    assert len(fake.writes) == 1 and not done.ok
    assert "check your Swiggy app" in done.notes[-1]


async def test_a_quantity_swiggy_did_not_accept_is_reported():
    fake = FakeInstamart(cap={"A": 1})
    w = await started(fake)
    done = await w.apply(plan_add(await w.read(), [line("A", "Onion", 2)]))
    assert not done.ok and done.problems == ["Onion: asked for 2, cart has 1"]


async def test_writer_can_only_read_the_cart_and_update_it():
    w = await started(FakeInstamart())
    for tool in ("checkout", "clear_cart", "confirm_order", "get_payment_options", "search_products"):
        with pytest.raises(ToolNotAllowed):
            await w._call(tool, {})


async def test_the_search_caller_still_cannot_write():
    c = InstamartCaller(FakeInstamart())
    for tool in ("update_cart", "get_cart", "checkout"):
        with pytest.raises(ToolNotAllowed):
            await c.call(tool, {})


async def test_no_address_means_no_cart_actions():
    w = CartWriter(FakeInstamart(addresses={"addresses": []}))
    assert not await w.start()
    assert await w.read() is None
