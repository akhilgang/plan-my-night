from recipe_cart.packs import parse_pack
from recipe_cart.pipeline import CartResult
from recipe_cart.render import render_text
from recipe_cart.schemas import CartLine, CartProposal, DishRequest, Ingredient, ProductOption


def result():
    paneer = Ingredient(name="paneer", qty=400, unit="g")
    o = ProductOption("S1", "Amul Malai Paneer", "Amul", "200 g", parse_pack("200 g"), 90, 100, 4.3,
                      None, True, go_to=True)
    p = CartProposal("paneer butter masala", 4, [CartLine(paneer, o, 2, 180, ["check quantity"])],
                     missing=[Ingredient(name="kasuri methi", qty=5, unit="g")],
                     skipped_pantry=[Ingredient(name="salt", qty=5, unit="g")],
                     dropped_optional=[], total=180, budget=600,
                     flags=["below Instamart's ₹99 minimum order"])
    req = DishRequest(dish="paneer butter masala", servings=4, items=[paneer], source="recipe_book")
    return CartResult(req, p, notes=["note one"], calls=4, seconds=2.5)


def test_render_text_has_the_essentials():
    out = render_text(result())
    for s in ("Paneer butter masala for 4", "recipe book", "Amul Malai Paneer", "200 g × 2", "₹180",
              "your usual", "check quantity", "Not found on Instamart: kasuri methi",
              "Skipped (you probably have these): salt", "₹180 of ₹600 budget", "₹99 minimum",
              "note one", "4 Swiggy calls", "Nothing was added to your cart"):
        assert s in out, s


def test_render_text_without_proposal():
    r = CartResult(None, None, notes=["'beef wellington' isn't in the recipe book"])
    assert "isn't in the recipe book" in render_text(r)
