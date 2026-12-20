import json
from pathlib import Path

import pytest

from recipe_cart.match import MatchRules, name_matches, options_from_search, rank
from recipe_cart.schemas import Ingredient

FIX = Path(__file__).parent / "fixtures"


def load(name):
    return json.loads((FIX / f"im_search_{name}.json").read_text())


def best(ing, fixture, go_to=frozenset()):
    ranked = rank(ing, options_from_search(load(fixture), go_to), MatchRules.load())
    return ranked[0] if ranked else None


def test_options_flatten_products_and_similar():
    opts = options_from_search(load("banana"))
    assert any(o.spin_id == "TGC03SSFWN" and not o.similar for o in opts)
    assert any(o.spin_id == "JLO0J9XUU5" and o.similar for o in opts)  # onion, a "similar" item
    o = next(o for o in opts if o.spin_id == "TGC03SSFWN")
    assert (o.price, o.mrp is not None, o.pack_text) == (78, True, "7 Pieces x 2")


def test_options_deduplicate_spin_ids():
    opts = options_from_search(load("yogurt"))
    ids = [o.spin_id for o in opts]
    assert len(ids) == len(set(ids))


@pytest.mark.parametrize("words,name,ok", [
    ("tomato", "Tomato (Tamatar)", True),
    ("tomato", "Hybrid Tomatoes", True),
    ("green chilli", "Green Chillies", True),
    ("fresh cream", "Amul Fresh Cream", True),
    ("cream", "Ice Cream Cone", True),       # word match only; exclusions do the rest
    ("paneer", "Amul Malai Paneer", True),
    ("paneer", "Paneer Tikka Masala Mix", True),
    ("rice", "Licorice", False),
    ("egg", "Eggless Cake", False),
    ("banana", "Daily Apple", False),
])
def test_name_matches(words, name, ok):
    assert name_matches(words, name) is ok


def test_banana_picks_cheapest_real_banana():
    o = best(Ingredient(name="banana", qty=6, unit="pcs"), "banana")
    assert o.spin_id == "P0JKXZXISY"  # Yelakki, 7 pieces for 40: covers 6 most cheaply


def test_banana_excludes_chips_cake_raw_and_apples():
    ranked = rank(Ingredient(name="banana", qty=6, unit="pcs"),
                  options_from_search(load("banana")), MatchRules.load())
    names = " | ".join(o.name.lower() for o in ranked)
    for bad in ("chips", "cake", "pancake", "raw", "apple", "stem"):
        assert bad not in names
    # "leaves" is not excluded (coriander/curry leaves are real ingredients);
    # banana leaves are a "similar" suggestion and rank below every direct hit.
    assert all(not o.similar for o in ranked[:3])


def test_yogurt_skips_flavoured_and_protein():
    ranked = rank(Ingredient(name="yogurt", qty=500, unit="g"),
                  options_from_search(load("yogurt")), MatchRules.load())
    names = " | ".join(o.name.lower() for o in ranked)
    for bad in ("blueberry", "mango", "strawberry", "smoothie", "protein", "amrakhand"):
        assert bad not in names
    assert ranked[0].name == "Epigamia Greek Yogurt - Natural"


def test_cost_to_cover_beats_cheapest_per_gram():
    # 400 g x 3 is cheapest per gram, but 85 g x 6 (510 g, ₹328) covers 500 g for less.
    o = best(Ingredient(name="yogurt", qty=500, unit="g"), "yogurt")
    assert o.spin_id == "B4APYWDWMY"


def test_curd_alias_finds_dahi_and_curd_not_mishti_doi():
    ranked = rank(Ingredient(name="curd", qty=500, unit="g"),
                  options_from_search(load("yogurt")), MatchRules.load())
    names = [o.name for o in ranked]
    assert "Mother Dairy Classic Curd" in names
    assert "Country Delight Ghar Jaisa Dahi" in names
    assert not any("doi" in n.lower() for n in names)
    assert ranked[0].spin_id == "62FSYC2LRN"  # 400 g for 52, x2 = 104


def test_apple_prefers_direct_results_over_similar():
    o = best(Ingredient(name="apple", qty=4, unit="pcs"), "apple")
    assert not o.similar
    assert "vinegar" not in o.name.lower() and "iphone" not in o.name.lower()


def test_go_to_item_ranks_first():
    o = best(Ingredient(name="banana", qty=6, unit="pcs"), "banana", go_to=frozenset({"AODY6XZFVF"}))
    assert o.spin_id == "AODY6XZFVF" and o.go_to


def test_out_of_stock_dropped():
    data = load("banana")
    for p in data["products"]:
        for v in p["variations"]:
            if v["spinId"] == "P0JKXZXISY":
                v["isInStockAndAvailable"] = False
    ranked = rank(Ingredient(name="banana", qty=6, unit="pcs"),
                  options_from_search(data), MatchRules.load())
    assert "P0JKXZXISY" not in [o.spin_id for o in ranked]


def test_asked_word_is_not_excluded():
    rules = MatchRules.load()
    data = {"products": [{"displayName": "Raw Banana", "variations": [{
        "spinId": "X1", "displayName": "Raw Banana (Kaccha Kela)", "quantityDescription": "2 Pieces",
        "price": {"mrp": 20, "offerPrice": 17}, "isInStockAndAvailable": True}]}]}
    ranked = rank(Ingredient(name="raw banana", qty=2, unit="pcs"), options_from_search(data), rules)
    assert [o.spin_id for o in ranked] == ["X1"]


def test_no_match_is_empty():
    assert rank(Ingredient(name="saffron", qty=1, unit="g"),
                options_from_search(load("banana")), MatchRules.load()) == []


def test_ingredient_validation():
    with pytest.raises(ValueError):
        Ingredient(name="milk", qty=0, unit="ml")
    with pytest.raises(ValueError):
        Ingredient(name="milk", qty=1, unit="cups")
    assert Ingredient(name="Milk ", qty=1, unit="ml").search == "milk"


def test_apple_never_falls_back_to_drinks_or_phones():
    data = load("apple")
    for p in data["products"]:            # real apples all out of stock
        for v in p["variations"]:
            v["isInStockAndAvailable"] = False
    ranked = rank(Ingredient(name="apple", qty=4, unit="pcs"), options_from_search(data), MatchRules.load())
    names = " | ".join(o.name.lower() for o in ranked)
    assert "iphone" not in names and "ors" not in names and "activ" not in names


def test_pieces_ingredient_skips_products_sold_by_volume():
    data = {"products": [{"variations": [
        {"spinId": "J", "displayName": "Alphonso Mango Pulp", "quantityDescription": "200 ml",
         "price": {"offerPrice": 20}, "isInStockAndAvailable": True},
        {"spinId": "M", "displayName": "Banganapalli Mango", "quantityDescription": "2 Pieces",
         "price": {"offerPrice": 90}, "isInStockAndAvailable": True}]}]}
    ranked = rank(Ingredient(name="mango pulp", qty=2, unit="pcs"), options_from_search(data), MatchRules.load())
    assert [o.spin_id for o in ranked] == []
    ranked = rank(Ingredient(name="mango", qty=2, unit="pcs"), options_from_search(data), MatchRules.load())
    assert [o.spin_id for o in ranked] == ["M"]


def test_grams_ingredient_still_matches_ml_pack():
    data = {"products": [{"variations": [
        {"spinId": "G", "displayName": "Amul Pure Ghee", "quantityDescription": "500 ml",
         "price": {"offerPrice": 330}, "isInStockAndAvailable": True}]}]}
    ranked = rank(Ingredient(name="ghee", qty=30, unit="g"), options_from_search(data), MatchRules.load())
    assert [o.spin_id for o in ranked] == ["G"]


# ---- live run 2026-12-20: recorded staple searches -------------------------------------------

def pick(name, qty, unit, fixture, search=""):
    ranked = rank(Ingredient(name=name, qty=qty, unit=unit, search=search),
                  options_from_search(load(fixture)), MatchRules.load())
    return ranked[0] if ranked else None


def test_onion_is_onion_not_spring_onion_or_combo():
    o = pick("onion", 250, "g", "onion")
    assert o.name == "Onion (Pyaz)" and o.pack_text == "1 kg"


def test_tomato_is_not_green_or_cherry_tomato():
    o = pick("tomato", 250, "g", "tomato")
    assert o.name == "Hybrid Tomato"


def test_green_onions_find_spring_onion():
    o = pick("green onions", 50, "g", "onion", search="green onions")
    assert "Spring Onion" in o.name


def test_fresh_coriander_leaves_never_match_coriander_spice():
    assert pick("fresh coriander leaves", 20, "g", "coriander", search="coriander") is None


def test_chili_spelling():
    o = pick("green chili", 10, "g", "green_chilli", search="green chili")
    assert o.name == "Green Chilli (Kaccha Lanka)" and o.price == 9
    assert name_matches("dried red chilies", "Dry Red Chilli", MatchRules.load().ignore_words)


def test_descriptors_dont_block_a_match():
    assert pick("garlic cloves", 30, "g", "garlic").name == "Garlic"
    assert pick("heavy cream", 100, "ml", "fresh_cream").name == "Amul Fresh Cream"
    assert name_matches("cooked rice", "Daawat Basmati Rice", MatchRules.load().ignore_words)
    assert name_matches("cloves", "Catch Cloves", MatchRules.load().ignore_words)


def test_parenthetical_names():
    o = pick("curd (plain yogurt)", 500, "g", "curd", search="curd (plain yogurt)")
    assert ("Curd" in o.name or "Dahi" in o.name) and "doi" not in o.name.lower()
    data = {"products": [{"variations": [{"spinId": "P", "displayName": "Aravalli Premium Thick Poha",
            "quantityDescription": "500 g", "price": {"offerPrice": 40}, "isInStockAndAvailable": True}]}]}
    r = rank(Ingredient(name="flattened rice (poha)", qty=200, unit="g", search="flattened rice"),
             options_from_search(data), MatchRules.load())
    assert [x.spin_id for x in r] == ["P"]


def test_lemon_juice_means_lemons_not_a_soft_drink():
    o = pick("lemon juice", 30, "ml", "lemon")
    assert o is not None and "Nimbooz" not in o.name and "Lemon" in o.name


def test_curd_for_curd_is_not_mishti_doi():
    ranked = rank(Ingredient(name="curd", qty=500, unit="g"), options_from_search(load("curd")), MatchRules.load())
    assert ranked and not any("doi" in o.name.lower() for o in ranked)


def _opt(name, pack="100 g", price=50.0):
    from recipe_cart.packs import parse_pack
    from recipe_cart.schemas import ProductOption
    return ProductOption(spin_id=name, name=name, brand="", pack_text=pack, pack=parse_pack(pack),
                         price=price, mrp=price, rating=None, max_quantity=5, in_stock=True,
                         similar=False, go_to=False)


def test_cream_is_never_a_face_cream():
    from recipe_cart.schemas import Ingredient
    rules = MatchRules.load()
    ing = Ingredient(name="fresh cream (optional)", qty=100, unit="ml", optional=True)
    face = _opt("NIVEA Soft Gel Face Moisturizer, Hyaluron & Niacinamide, Face Cream", "50 ml", 144)
    assert rank(ing, [face], rules) == []


def test_peanuts_are_not_a_namkeen_snack():
    from recipe_cart.schemas import Ingredient
    rules = MatchRules.load()
    ing = Ingredient(name="peanuts", qty=50, unit="g")
    raw = _opt("Tata Sampann Peanuts (Moongphali)", "500 g", 110)
    snack = _opt("Bikano Tasty Peanut", "400 g", 96)
    assert [o.name for o in rank(ing, [snack, raw], rules)] == [raw.name]


def _one(image):
    v = {"spinId": "S1", "displayName": "Onion (Pyaz)", "quantityDescription": "1 kg",
         "price": {"offerPrice": 58, "mrp": 79}, "isInStockAndAvailable": True}
    if image is not None:
        v["imageUrl"] = image
    return {"products": [{"displayName": "Onion (Pyaz)", "variations": [v]}]}


def test_product_image_is_kept_from_swiggys_image_host():
    url = "https://media-assets.swiggy.com/swiggy/image/upload/NI_CATALOG/IMAGES/CIW/2026/12/15/ab-1.png"
    (o,) = options_from_search(_one(url))
    assert o.image_url == url


@pytest.mark.parametrize("bad", [None, "", "http://media-assets.swiggy.com/swiggy/image/upload/x.png",
                                 "https://evil.example/x.png",
                                 "https://media-assets.swiggy.com/swiggy/image/upload/x.png');background:url(1",
                                 "https://media-assets.swiggy.com.evil.example/x.png"])
def test_other_image_urls_are_dropped(bad):
    (o,) = options_from_search(_one(bad))
    assert o.image_url is None


def test_a_pack_without_a_photo_uses_its_sibling_packs_photo():
    url = "https://media-assets.swiggy.com/swiggy/image/upload/NI_CATALOG/IMAGES/ciw/masti-1.png"
    base = {"displayName": "Amul Masti Dahi", "price": {"offerPrice": 37}, "isInStockAndAvailable": True}
    data = {"products": [{"displayName": "Amul Masti Dahi", "variations": [
        {**base, "spinId": "A", "quantityDescription": "380 g x 2"},
        {**base, "spinId": "B", "quantityDescription": "380 g", "imageUrl": url}]}]}
    assert [o.image_url for o in options_from_search(data)] == [url, url]
