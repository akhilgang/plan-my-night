from recipe_cart.cart import build_cart
from recipe_cart.packs import parse_pack
from recipe_cart.schemas import Ingredient, ProductOption


def opt(sid, price, pack="200 g", max_q=None, name=None):
    return ProductOption(spin_id=sid, name=name or sid, brand="", pack_text=pack,
                         pack=parse_pack(pack), price=price, mrp=price, rating=4.0,
                         max_quantity=max_q, in_stock=True)


def ing(name, qty=200, unit="g", optional=False):
    return Ingredient(name=name, qty=qty, unit=unit, optional=optional)


def cart(picks, budget=None, **kw):
    return build_cart("paneer butter masala", 4, picks, budget=budget, **kw)


def test_pack_count_and_total():
    c = cart([(ing("paneer", 500), [opt("P", 90, "200 g")])])
    (line,) = c.lines
    assert (line.packs, line.line_total, c.total) == (3, 270, 270)
    assert line.flags == []


def test_missing_ingredient_reported():
    c = cart([(ing("saffron", 1), [])])
    assert c.lines == [] and [i.name for i in c.missing] == ["saffron"]


def test_unit_mismatch_buys_one_and_flags():
    c = cart([(ing("cream", 200, "ml"), [opt("C", 60, "1 Unit")])])
    (line,) = c.lines
    assert line.packs == 1 and "check quantity" in line.flags


def test_max_quantity_cap_is_flagged():
    c = cart([(ing("paneer", 1000), [opt("P", 90, "200 g", max_q=2)])])
    (line,) = c.lines
    assert line.packs == 2
    assert any("only 2 per order" in f for f in line.flags)


def test_under_minimum_order_flagged():
    c = cart([(ing("onion", 500), [opt("O", 57, "1 kg")])])
    assert any("₹99 minimum" in f for f in c.flags)


def test_over_budget_drops_optional_first():
    picks = [(ing("paneer", 400), [opt("P", 100, "200 g")]),
             (ing("kasuri methi", 10, optional=True), [opt("K", 80, "25 g")])]
    c = cart(picks, budget=250)
    assert [l.product.spin_id for l in c.lines] == ["P"]
    assert [i.name for i in c.dropped_optional] == ["kasuri methi"]
    assert c.total == 200 and not any("over budget" in f for f in c.flags)


def test_over_budget_switches_to_cheaper_and_says_so():
    picks = [(ing("paneer", 200), [opt("PREMIUM", 150, "200 g", name="Premium Paneer"),
                                   opt("BASIC", 90, "200 g", name="Basic Paneer")])]
    c = cart(picks, budget=100)
    (line,) = c.lines
    assert line.product.spin_id == "BASIC"
    assert any("cheaper" in f and "Premium Paneer" in f for f in line.flags)


def test_still_over_budget_reports_gap():
    c = cart([(ing("paneer", 200), [opt("P", 150)])], budget=100)
    assert c.total == 150
    assert any("over budget by ₹50" in f for f in c.flags)


def test_within_budget_keeps_first_choice():
    picks = [(ing("paneer", 200), [opt("PREMIUM", 150), opt("BASIC", 90)])]
    c = cart(picks, budget=500)
    assert c.lines[0].product.spin_id == "PREMIUM" and c.lines[0].flags == []


def test_skipped_pantry_carried_through():
    c = cart([(ing("paneer"), [opt("P", 90)])], skipped_pantry=[ing("salt", 5)])
    assert [i.name for i in c.skipped_pantry] == ["salt"]


def test_budget_swap_prefers_option_that_covers_quantity():
    picks = [(ing("curd", 500), [opt("PREMIUM", 328, "85 g x 6"),
                                 opt("CAPPED", 70, "400 g", max_q=1),   # cheapest, but only 400 g
                                 opt("COVERS", 52, "400 g")])]          # 2 x 52 = 104 for 800 g
    c = cart(picks, budget=200)
    (line,) = c.lines
    assert (line.product.spin_id, line.packs, line.line_total) == ("COVERS", 2, 104)
