import xml.etree.ElementTree as ET

import pytest

from app.art import CATEGORIES, EMBLEM, HERO, STEPS, category, icon_kind, ingredient_svg, spend_split


@pytest.mark.parametrize("name,kind", [
    ("onion", "onion"), ("onions", "onion"), ("spring onion", "onion"), ("tomato puree", "tomato"),
    ("green chilli", "chilli"), ("garlic cloves", "garlic"), ("paneer", "cheese"), ("curd", "milk"),
    ("plain yogurt", "milk"), ("fresh cream", "milk"), ("butter", "butter"), ("ghee", "butter"),
    ("basmati rice", "grain"), ("flattened rice (poha)", "grain"), ("yellow moong dal", "lentil"),
    ("eggs", "egg"), ("boneless chicken pieces", "chicken"), ("pav buns", "bread"),
    ("banana", "banana"), ("apple", "apple"), ("lemon juice", "lemon"), ("fresh spinach", "leaf"),
    ("coriander leaves", "leaf"), ("capsicum", "capsicum"), ("peas", "peas"), ("ginger", "ginger"),
    ("potatoes", "potato"), ("carrot", "carrot"), ("peanuts", "nut"),
    # what the product is wins over the vegetable in its name
    ("ginger garlic paste", "jar"), ("chilli powder", "jar"), ("garam masala", "jar"),
    ("soy sauce", "bottle"), ("mustard oil", "bottle"), ("something unusual", "bag"),
])
def test_icon_kind(name, kind):
    assert icon_kind(name) == kind


def test_categories():
    assert category("onion") == "Vegetables & fruit"
    assert category("paneer") == "Dairy"
    assert category("basmati rice") == "Grains & dal"
    assert category("eggs") == "Eggs & meat"
    assert category("soy sauce") == "Pantry & other"
    assert [c for c, _ in CATEGORIES] == ["Vegetables & fruit", "Dairy", "Grains & dal",
                                          "Eggs & meat", "Pantry & other"]


def test_spend_split_keeps_fixed_order_and_drops_empty():
    rows = spend_split([("eggs", 58), ("onion", 58), ("tomato", 20), ("paneer", 165)])
    assert [(r.name, r.amount) for r in rows] == [
        ("Vegetables & fruit", 78), ("Dairy", 165), ("Eggs & meat", 58)]
    assert round(sum(r.share for r in rows), 6) == 1
    # colour follows the category, not its rank: dairy keeps slot 2 even when produce is absent
    only_dairy = spend_split([("paneer", 165)])
    assert only_dairy[0].color == rows[1].color


def test_spend_split_empty():
    assert spend_split([]) == []


@pytest.mark.parametrize("svg", [EMBLEM, HERO, *STEPS, *(ingredient_svg(k) for k in [
    "onion", "tomato", "paneer", "rice", "eggs", "soy sauce", "zzz"])])
def test_svgs_are_well_formed(svg):
    root = ET.fromstring(svg)
    assert root.tag.endswith("svg") and root.get("viewBox")


def test_thumbnail_asks_swiggy_for_a_small_image():
    from app.art import thumb_url
    url = "https://media-assets.swiggy.com/swiggy/image/upload/NI_CATALOG/IMAGES/CIW/a-1.png"
    assert thumb_url(url) == ("https://media-assets.swiggy.com/swiggy/image/upload/"
                              "fl_lossy,f_auto,q_auto,w_96,h_96,c_pad,b_white/NI_CATALOG/IMAGES/CIW/a-1.png")
    assert thumb_url(None) is None
