import pytest

from recipe_cart.dishes import (DishNotFound, RecipeBook, ingredients_for, parse_request,
                                parse_typed, split_pantry)
from recipe_cart.llm import LLMUnavailable
from recipe_cart.schemas import Ingredient


@pytest.mark.parametrize("text,expected", [
    ("Paneer butter masala for 4, under ₹600", ("paneer butter masala", 4, 600)),
    ("dal tadka for 2", ("dal tadka", 2, None)),
    ("veg pulao under 300", ("veg pulao", 2, 300)),
    ("Chicken curry for 6 people under Rs 800", ("chicken curry", 6, 800)),
    ("poha", ("poha", 2, None)),
    ("egg curry for 20", ("egg curry", 12, None)),   # capped at servings_max
])
def test_parse_request(text, expected):
    assert parse_request(text) == expected


def test_parse_typed_list():
    items = parse_typed("paneer 400 g\nfresh cream 200ml, eggs 6\ntomato 1 kg\nbutter")
    got = [(i.name, i.qty, i.unit) for i in items]
    assert got == [("paneer", 400, "g"), ("fresh cream", 200, "ml"), ("eggs", 6, "pcs"),
                   ("tomato", 1000, "g"), ("butter", 1, "pcs")]


def test_recipe_book_scales_to_servings():
    book = RecipeBook.load()
    r4 = book.get("paneer butter masala", 4)
    r2 = book.get("Paneer Butter Masala", 2)
    p4 = next(i for i in r4.items if i.name == "paneer")
    p2 = next(i for i in r2.items if i.name == "paneer")
    assert p2.qty == p4.qty / 2 and r2.servings == 2 and r2.source == "recipe_book"


def test_recipe_book_scaling_rounds_pieces_up():
    r = RecipeBook.load().get("masala omelette", 3)
    eggs = next(i for i in r.items if i.name == "eggs")
    assert eggs.unit == "pcs" and float(eggs.qty).is_integer() and eggs.qty >= 3


def test_recipe_book_close_spelling():
    assert RecipeBook.load().get("paneer butter masla", 4).dish == "paneer butter masala"


def test_recipe_book_unknown_is_none():
    assert RecipeBook.load().get("beef wellington", 4) is None


def test_recipe_book_has_enough_dishes():
    assert len(RecipeBook.load().names()) >= 20


def test_split_pantry():
    items = [Ingredient(name="paneer", qty=400, unit="g"),
             Ingredient(name="salt", qty=5, unit="g"),
             Ingredient(name="turmeric powder", qty=2, unit="g"),
             Ingredient(name="cooking oil", qty=30, unit="ml")]
    buy, skipped = split_pantry(items)
    assert [i.name for i in buy] == ["paneer"]
    assert [i.name for i in skipped] == ["salt", "turmeric powder", "cooking oil"]


def test_split_pantry_can_keep_everything():
    items = [Ingredient(name="salt", qty=5, unit="g")]
    assert split_pantry(items, include_pantry=True) == (items, [])


class FakeGroq:
    def __init__(self, out=None, exc=None):
        self.out, self.exc, self.calls = out, exc, 0

    async def complete_json(self, models, system, user, max_tokens=800):
        self.calls += 1
        if self.exc:
            raise self.exc
        return self.out


async def test_groq_result_used_and_validated():
    g = FakeGroq({"dish": "Shahi Paneer", "servings": 4, "items": [
        {"name": "paneer", "search": "paneer", "qty": 400, "unit": "g"},
        {"name": "cream", "search": "fresh cream", "qty": 200, "unit": "ml", "optional": False},
        {"name": "bad", "qty": -1, "unit": "g"},               # dropped
        {"name": "milk", "qty": 1, "unit": "cups"},             # dropped
    ]})
    req = await ingredients_for("shahi paneer for 4", groq=g, models=["m"])
    assert req.source == "groq" and req.servings == 4
    assert [i.name for i in req.items] == ["paneer", "cream"]


async def test_groq_servings_follow_request():
    g = FakeGroq({"dish": "x", "servings": 2, "items": [{"name": "paneer", "qty": 400, "unit": "g"}]})
    assert (await ingredients_for("shahi paneer for 4", groq=g, models=["m"])).servings == 4


async def test_falls_back_to_recipe_book_when_groq_unavailable():
    req = await ingredients_for("dal tadka for 2", groq=FakeGroq(exc=LLMUnavailable("429")), models=["m"])
    assert req.source == "recipe_book" and req.dish == "dal tadka"


async def test_falls_back_when_groq_returns_nothing_usable():
    req = await ingredients_for("dal tadka for 2", groq=FakeGroq({"items": "nope"}), models=["m"])
    assert req.source == "recipe_book"


async def test_recipe_book_tried_first_without_groq():
    req = await ingredients_for("poha for 2", groq=None)
    assert req.source == "recipe_book"


async def test_unknown_dish_without_groq_raises():
    with pytest.raises(DishNotFound):
        await ingredients_for("beef wellington for 2", groq=None)


async def test_items_capped():
    g = FakeGroq({"dish": "x", "servings": 2, "items": [
        {"name": f"thing{n}", "qty": 1, "unit": "pcs", "optional": n < 5} for n in range(15)]})
    req = await ingredients_for("x for 2", groq=g, models=["m"], max_items=10)
    assert len(req.items) == 10
    assert sum(not i.optional for i in req.items) == 10  # required items kept first


async def test_cap_drops_pantry_items_before_real_ones():
    g = FakeGroq({"dish": "x", "servings": 2, "items": [
        {"name": "salt", "qty": 5, "unit": "g"}, {"name": "cooking oil", "qty": 30, "unit": "ml"}]
        + [{"name": f"thing{n}", "qty": 1, "unit": "pcs"} for n in range(10)]})
    req = await ingredients_for("x for 2", groq=g, models=["m"], max_items=10)
    assert {i.name for i in req.items} == {f"thing{n}" for n in range(10)}


def test_pantry_matches_spelling_and_powder_variants():
    names = ["chili powder", "garam masala powder", "black pepper powder", "cumin powder", "paneer",
             "sesame oil"]
    buy, skipped = split_pantry([Ingredient(name=n, qty=5, unit="g") for n in names])
    assert [i.name for i in buy] == ["paneer", "sesame oil"]
