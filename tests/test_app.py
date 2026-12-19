from streamlit.testing.v1 import AppTest

SCRIPT = """
import asyncio
from app.ui import render_page
from recipe_cart.pipeline import plan_cart
from tests.fake_instamart import FakeInstamart

def run(text, typed, include_pantry):
    return asyncio.run(plan_cart(text, FakeInstamart(), typed=typed, include_pantry=include_pantry))

render_page(run)
"""


def app():
    return AppTest.from_string(SCRIPT, default_timeout=10).run()


def test_page_loads_with_examples():
    at = app()
    assert not at.exception
    assert at.title[0].value == "Recipe Cart"
    assert at.button(key="go")


def test_typed_list_builds_cart():
    at = app()
    at.text_input(key="dish").input("banana yogurt bowl for 2 under 500")
    at.toggle(key="own_list").set_value(True).run()
    at.text_area(key="items").input("banana 6 pcs\nyogurt 500 g\nsaffron 1 g\nsalt 5 g")
    at.button(key="go").click().run()
    assert not at.exception
    md = " ".join(m.value for m in at.markdown)
    assert "Yelakki Banana" in md and "Epigamia Greek Yogurt - Natural" in md
    assert "₹368" in md and "₹500" in md
    assert "saffron" in md and "salt" in md
    assert "Nothing is added to your Swiggy cart" in md


def test_unknown_dish_shows_message():
    at = app()
    at.text_input(key="dish").input("beef wellington")
    at.button(key="go").click().run()
    assert not at.exception
    assert any("recipe book" in w.value for w in at.warning)
