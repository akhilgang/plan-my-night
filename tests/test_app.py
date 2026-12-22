from streamlit.testing.v1 import AppTest

SCRIPT = """
import asyncio
from app.ui import render_page
from recipe_cart.pipeline import plan_cart
from tests.fake_instamart import FakeInstamart

def run(text, typed, include_pantry):
    return asyncio.run(plan_cart(text, FakeInstamart(), typed=typed, include_pantry=include_pantry))

render_page(run, demo={demo})
"""


def app(demo=False):
    return AppTest.from_string(SCRIPT.format(demo=demo), default_timeout=10).run()


def html(at):
    return " ".join(m.value for m in at.markdown)


def test_page_loads_with_hero_and_examples():
    at = app()
    assert not at.exception
    assert "Recipe Cart" in html(at)
    assert at.button(key="go")
    assert at.button(key="ex0")


def test_typed_list_builds_cart():
    at = app()
    at.text_input(key="dish").input("banana yogurt bowl for 2 under 500")
    at.toggle(key="own_list").set_value(True).run()
    at.text_area(key="items").input("banana 6 pcs\nyogurt 500 g\nsaffron 1 g\nsalt 5 g")
    at.button(key="go").click().run()
    assert not at.exception
    md = html(at)
    assert "Yelakki Banana" in md and "Epigamia Greek Yogurt - Natural" in md
    assert "₹368" in md and "₹500" in md and "₹132" in md   # total, budget, left
    assert "rc-line" in md and "your usual" in md
    assert "saffron" in md and "salt" in md
    assert "Nothing is added to your Swiggy cart" in md


def test_names_are_escaped():
    at = app()
    at.toggle(key="own_list").set_value(True).run()
    at.text_area(key="items").input("<b>banana</b> 6 pcs")
    at.button(key="go").click().run()
    assert "<b>banana</b>" not in html(at)


def test_example_chip_runs_that_dish():
    at = app()
    at.button(key="ex1").click().run()
    assert not at.exception
    assert "Dal tadka" in html(at)


def test_unknown_dish_shows_message():
    at = app()
    at.text_input(key="dish").input("beef wellington")
    at.button(key="go").click().run()
    assert not at.exception
    assert any("recipe book" in w.value for w in at.warning)


def test_demo_banner():
    assert "demo data" in html(app(demo=True)).lower()
    assert "demo data" not in html(app()).lower()


def test_first_screen_explains_the_app_with_pictures():
    md = html(app())
    assert "How it works" in md and md.count("<svg") >= 4   # emblem, hero, 3 steps


def test_cart_shows_where_the_money_goes():
    at = app()
    at.toggle(key="own_list").set_value(True).run()
    at.text_area(key="items").input("banana 6 pcs\nyogurt 500 g")
    at.button(key="go").click().run()
    md = html(at)
    assert "Where the money goes" in md
    assert "Vegetables &amp; fruit" in md and "Dairy" in md
    assert "How it works" not in md                        # steps give way to the cart
    assert 'class="rc-icon"' in md and "<svg" in md.split('class="rc-icon"')[1][:200]


def test_product_photo_sits_over_the_drawing():
    from app.ui import _line
    from recipe_cart.packs import parse_pack
    from recipe_cart.schemas import CartLine, Ingredient, ProductOption
    url = "https://media-assets.swiggy.com/swiggy/image/upload/NI_CATALOG/IMAGES/CIW/a-1.png"
    o = ProductOption(spin_id="S", name="Onion (Pyaz)", brand="", pack_text="1 kg", pack=parse_pack("1 kg"),
                      price=58, mrp=79, rating=None, max_quantity=5, in_stock=True, image_url=url)
    line = CartLine(ingredient=Ingredient(name="onion", qty=500, unit="g"), product=o, packs=1,
                    line_total=58, flags=[])
    out = _line(line)
    assert "<svg" in out                                       # drawing stays as the fallback
    assert 'class="rc-photo"' in out and "w_96,h_96" in out and "background-image:url(" in out
    assert 'aria-label="Onion (Pyaz)"' in out and "<img" not in out
    no_photo = _line(CartLine(ingredient=line.ingredient, product=ProductOption(
        **{**o.__dict__, "image_url": None}), packs=1, line_total=58, flags=[]))
    assert "rc-photo" not in no_photo


CART_SCRIPT = """
import asyncio
import tests.fake_instamart as f
from app.ui import render_page, CartActions
from recipe_cart.pipeline import plan_cart
from recipe_cart.swiggy.cart_writer import apply_add, preview_add

if not hasattr(f, "APP_FAKE"):
    f.APP_FAKE = f.FakeInstamart(cart=[{"spinId": "Z", "skuId": "z1", "displayName": "Dish soap", "quantity": 1}])
fake = f.APP_FAKE

def run(text, typed, include_pantry):
    return asyncio.run(plan_cart(text, fake, typed=typed, include_pantry=include_pantry))

cart = CartActions(preview=lambda lines: asyncio.run(preview_add(fake, lines)),
                   apply=lambda plan: asyncio.run(apply_add(fake, plan)))
render_page(run, cart=cart)
"""


def cart_app():
    import tests.fake_instamart as f
    if hasattr(f, "APP_FAKE"):
        del f.APP_FAKE
    at = AppTest.from_string(CART_SCRIPT, default_timeout=10).run()
    at.toggle(key="own_list").set_value(True).run()
    at.text_area(key="items").input("banana 6 pcs")
    at.button(key="go").click().run()
    return at, f


def test_add_to_cart_shows_a_review_before_anything_changes():
    at, f = cart_app()
    assert at.button(key="cart_add")
    at.button(key="cart_add").click().run()
    assert not at.exception
    md = html(at)
    assert "Yelakki Banana" in md and "Dish soap" in md          # added, and kept as it is
    assert f.APP_FAKE.writes == []                               # nothing written yet
    assert at.button(key="cart_confirm") and at.button(key="cart_cancel")


def test_confirm_adds_to_the_cart_and_says_so():
    at, f = cart_app()
    at.button(key="cart_add").click().run()
    at.button(key="cart_confirm").click().run()
    assert not at.exception
    assert len(f.APP_FAKE.writes) == 1
    assert {i["spinId"] for i in f.APP_FAKE.cart} >= {"Z"} and len(f.APP_FAKE.cart) == 2
    md = html(at)
    assert "Added to your Instamart cart" in md and "check out" in md


def test_cancel_writes_nothing():
    at, f = cart_app()
    at.button(key="cart_add").click().run()
    at.button(key="cart_cancel").click().run()
    assert f.APP_FAKE.writes == [] and at.button(key="cart_add")
