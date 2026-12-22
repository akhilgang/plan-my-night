from recipe_cart.pipeline import plan_cart
from tests.fake_instamart import ADDRESS, FakeInstamart


async def test_typed_list_end_to_end():
    fake = FakeInstamart()
    r = await plan_cart("banana smoothie for 2 under ₹500", fake,
                        typed="banana 6 pcs\nyogurt 500 g\nsalt 5 g")
    p = r.proposal
    assert r.request.source == "typed" and p.servings == 2 and p.budget == 500
    assert {l.ingredient.name: l.product.spin_id for l in p.lines} == {
        "banana": "P0JKXZXISY", "yogurt": "B4APYWDWMY"}
    assert p.total == 40 + 328
    assert [i.name for i in p.skipped_pantry] == ["salt"]
    tools = [n for _, n, _ in fake.calls]
    assert tools[0] == "get_addresses"
    assert tools.count("search_products") == 2 and tools.count("your_go_to_items") == 1
    assert all(a.get("addressId") == ADDRESS for _, n, a in fake.calls if n != "get_addresses")


async def test_go_to_item_preferred_and_shown():
    r = await plan_cart("x", FakeInstamart(), typed="yogurt 500 g")
    (line,) = r.proposal.lines
    assert line.product.go_to


async def test_unknown_product_goes_to_missing():
    r = await plan_cart("x", FakeInstamart(), typed="saffron 1 g")
    assert [i.name for i in r.proposal.missing] == ["saffron"]


async def test_recipe_book_dish_without_groq():
    r = await plan_cart("masala omelette for 2", FakeInstamart())
    assert r.request.source == "recipe_book"
    assert r.proposal is not None   # recorded staples (eggs, onion, tomato...) give real lines
    assert {l.ingredient.name for l in r.proposal.lines} >= {"eggs", "onion"}


async def test_rate_limit_stops_and_reports():
    fake = FakeInstamart(rate_limit_after=2)  # get_addresses, go-to ok; searches limited
    r = await plan_cart("x", fake, typed="banana 6 pcs\napple 4 pcs\nyogurt 500 g")
    assert r.rate_limited
    assert any("rate limit" in n.lower() for n in r.notes)
    assert len(fake.calls) <= 4


async def test_no_address_stops_before_searching():
    fake = FakeInstamart(addresses={"addresses": []})
    r = await plan_cart("x", fake, typed="banana 6 pcs")
    assert r.proposal is None and any("address" in n.lower() for n in r.notes)
    assert [n for _, n, _ in fake.calls] == ["get_addresses"]


async def test_unknown_dish_without_groq_is_a_note_not_a_crash():
    fake = FakeInstamart()
    r = await plan_cart("beef wellington", fake)
    assert r.proposal is None and fake.calls == []
    assert any("recipe book" in n for n in r.notes)


async def test_include_pantry():
    r = await plan_cart("x", FakeInstamart(), typed="banana 6 pcs\nsalt 5 g", include_pantry=True)
    assert r.proposal.skipped_pantry == [] and [i.name for i in r.proposal.missing] == ["salt"]


async def test_unsearched_items_are_not_called_missing():
    fake = FakeInstamart(rate_limit_after=3)  # address, go-to, banana ok; apple limited
    r = await plan_cart("x", fake, typed="banana 6 pcs\napple 4 pcs")
    assert [l.ingredient.name for l in r.proposal.lines] == ["banana"]
    assert r.proposal.missing == []
    assert any("not checked" in n and "apple" in n for n in r.notes)


async def test_duplicate_ingredients_are_merged():
    r = await plan_cart("x", FakeInstamart(), typed="banana 4 pcs\nbanana 4 pcs")
    (line,) = r.proposal.lines
    assert line.ingredient.qty == 8 and line.packs == 1   # one 7 pieces x 2 pack covers 8
