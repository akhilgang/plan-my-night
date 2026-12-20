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
