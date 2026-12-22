import pytest

from recipe_cart.packs import Pack, packs_needed, parse_pack


@pytest.mark.parametrize("text,expected", [
    ("400 g", Pack("g", 400, 1)),
    ("85 g x 6", Pack("g", 85, 6)),
    ("1 kg", Pack("g", 1000, 1)),
    ("1 kg x 3", Pack("g", 1000, 3)),
    ("180 ml", Pack("ml", 180, 1)),
    ("150 ml x 4", Pack("ml", 150, 4)),
    ("1 ltr", Pack("ml", 1000, 1)),
    ("1.5 L", Pack("ml", 1500, 1)),
    ("7 Pieces x 2", Pack("pcs", 7, 2)),
    ("1 Piece", Pack("pcs", 1, 1)),
    ("15 pieces", Pack("pcs", 15, 1)),
    ("6 pcs", Pack("pcs", 6, 1)),
    ("1 pc (approx 500 g)", Pack("g", 500, 1)),
    ("1 Pack (200 g)", Pack("g", 200, 1)),
])
def test_parse_pack(text, expected):
    assert parse_pack(text) == expected


@pytest.mark.parametrize("text", ["1 Combo", "1 Large", "1 Medium", "1 Unit", "", None])
def test_unparseable_pack_is_none(text):
    assert parse_pack(text) is None


def test_pack_total():
    assert Pack("g", 85, 6).total == 510


def test_packs_needed_rounds_up():
    assert packs_needed(Pack("g", 200, 1), 500, "g") == 3


def test_packs_needed_exact_fit():
    assert packs_needed(Pack("g", 500, 1), 500, "g") == 1


def test_multipack_counts_whole_bundle():
    # "85 g x 6" is sold as one bundle of 510 g
    assert packs_needed(Pack("g", 85, 6), 600, "g") == 2


def test_packs_needed_capped_at_max_quantity():
    assert packs_needed(Pack("g", 100, 1), 1000, "g", max_quantity=4) == 4


def test_unit_mismatch_is_none():
    assert packs_needed(Pack("pcs", 1, 1), 500, "g") is None


def test_unknown_pack_is_none():
    assert packs_needed(None, 500, "g") is None


def test_grams_and_millilitres_are_interchangeable_for_cooking():
    assert packs_needed(Pack("g", 100, 1), 150, "ml") == 2
    assert packs_needed(Pack("ml", 250, 1), 100, "g") == 1


def test_pieces_and_weight_still_differ():
    assert packs_needed(Pack("pcs", 6, 1), 300, "g") is None
