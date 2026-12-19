"""Pick Instamart products for an ingredient (pure: works on recorded search results).

Instamart search is noisy ("banana" also returns apples and banana chips), so a
product must (1) name the ingredient, (2) not be a snack/flavoured/processed
variant the ingredient didn't ask for, and (3) be in stock. Survivors rank:
usual items first, own-name over alias match, direct results over "similar"
suggestions, cheapest way to cover the quantity, then price per unit, then rating.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from recipe_cart.packs import packs_needed, parse_pack
from recipe_cart.schemas import Ingredient, ProductOption

_RULES = Path(__file__).resolve().parent.parent / "config" / "match.yaml"
_WORD = re.compile(r"[a-z]+")


def _tokens(text: str) -> list[str]:
    return _WORD.findall(text.lower())


def _word_in(word: str, tokens: list[str]) -> bool:
    forms = {word, word + "s", word + "es"}
    if word.endswith("y"):
        forms.add(word[:-1] + "ies")
    for suffix in ("es", "s"):
        if word.endswith(suffix):
            forms.add(word[: -len(suffix)])
    return any(t in forms for t in tokens)


def name_matches(words: str, name: str, ignore: frozenset[str] = frozenset()) -> bool:
    """Every (non-ignored) word of `words` appears in `name`, singular or plural."""
    wanted = [w for w in _tokens(words) if w not in ignore]
    tokens = _tokens(name)
    return bool(wanted) and all(_word_in(w, tokens) for w in wanted)


@dataclass(frozen=True)
class MatchRules:
    exclude: tuple[str, ...] = ()
    aliases: dict[str, list[str]] = field(default_factory=dict)
    ignore_words: frozenset[str] = frozenset()

    @classmethod
    def load(cls, path: Path = _RULES) -> "MatchRules":
        raw = yaml.safe_load(path.read_text()) or {}
        return cls(tuple(raw.get("exclude", [])), dict(raw.get("aliases", {})),
                   frozenset(raw.get("ignore_words", [])))

    def excluded(self, ing: Ingredient, name: str) -> bool:
        asked = " " + " ".join(_tokens(f"{ing.name} {ing.search}")) + " "
        have = " " + " ".join(_tokens(name)) + " "
        return any(f" {w} " in have and f" {w} " not in asked for w in self.exclude)

    def alias_terms(self, ing: Ingredient) -> list[str]:
        out = []
        for key, alts in self.aliases.items():
            if key in _tokens(ing.name) or key in _tokens(ing.search):
                out += [ing.name.replace(key, a) for a in alts]
        return out


def _variations(data: dict):
    for key in ("products", "similarProducts"):
        for p in data.get(key) or []:
            for v in p.get("variations") or []:
                yield v, p, key == "similarProducts"


def _float(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def options_from_search(data: dict, go_to: frozenset[str] = frozenset()) -> list[ProductOption]:
    seen, out = set(), []
    for v, p, similar in _variations(data):
        sid = v.get("spinId")
        price = v.get("price") or {}
        amount = price.get("offerPrice") or price.get("mrp")
        if not sid or sid in seen or amount is None:
            continue
        seen.add(sid)
        out.append(ProductOption(
            spin_id=sid,
            name=v.get("displayName") or p.get("displayName") or "",
            brand=v.get("brandName") or p.get("brand") or "",
            pack_text=v.get("quantityDescription") or "",
            pack=parse_pack(v.get("quantityDescription")),
            price=float(amount),
            mrp=_float(price.get("mrp")),
            rating=_float((v.get("rating") or {}).get("value")),
            max_quantity=v.get("maxQuantity"),
            in_stock=bool(v.get("isInStockAndAvailable")),
            similar=similar,
            go_to=sid in go_to,
        ))
    return out


def _sort_key(ing: Ingredient, o: ProductOption, alias_only: bool):
    n = packs_needed(o.pack, ing.qty, ing.unit, o.max_quantity)
    known = n is not None
    covers = known and n * o.pack.total >= ing.qty - 1e-9
    cost = n * o.price if known else o.price
    unit_price = o.price / o.pack.total if known else math.inf
    return (not o.go_to, alias_only, o.similar, not known, not covers,
            cost, unit_price, -(o.rating or 0))


def rank(ing: Ingredient, options: list[ProductOption], rules: MatchRules) -> list[ProductOption]:
    own = [ing.search, ing.name]
    aliases = rules.alias_terms(ing)
    scored = []
    for o in options:
        if not o.in_stock or rules.excluded(ing, o.name):
            continue
        if ing.unit == "pcs" and o.pack is not None and o.pack.unit == "ml":
            continue  # counted things (apples, eggs) are never sold by volume: that's a drink
        if any(name_matches(t, o.name, rules.ignore_words) for t in own):
            scored.append((_sort_key(ing, o, False), o))
        elif any(name_matches(t, o.name, rules.ignore_words) for t in aliases):
            scored.append((_sort_key(ing, o, True), o))
    scored.sort(key=lambda s: s[0])
    return [o for _, o in scored]
