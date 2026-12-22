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
_PARENS = re.compile(r"\(([^)]*)\)")
# One spelling for words Instamart and LLMs spell differently.
_SPELL = {"chili": "chilli", "chilies": "chillies", "chilis": "chillies", "chilly": "chilli",
          "chillis": "chillies", "dhania": "dhaniya", "yoghurt": "yogurt"}


def _tokens(text: str) -> list[str]:
    return [_SPELL.get(t, t) for t in _WORD.findall(text.lower())]


def _word_in(word: str, tokens: list[str]) -> bool:
    forms = {word, word + "s", word + "es"}
    if word.endswith("y"):
        forms.add(word[:-1] + "ies")
    for suffix in ("es", "s"):
        if word.endswith(suffix):
            forms.add(word[: -len(suffix)])
    return any(t in forms for t in tokens)


def _wanted(words: str, ignore: frozenset[str]) -> list[str]:
    all_words = _tokens(words)
    return [w for w in all_words if w not in ignore] or all_words   # "cloves" alone still means cloves


def name_matches(words: str, name: str, ignore: frozenset[str] = frozenset()) -> bool:
    """Every (non-ignored) word of `words` appears in `name`, singular or plural."""
    wanted = _wanted(words, ignore)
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

    def excluded(self, term: str, name: str) -> bool:
        """name has an excluded word/phrase that the matched term didn't ask for."""
        asked = _wanted(term, self.ignore_words)
        have = " " + " ".join(_tokens(name)) + " "
        for phrase in self.exclude:
            words = _tokens(phrase)
            if f" {' '.join(words)} " in have and not all(_word_in(w, asked) for w in words):
                return True
        return False

    def own_terms(self, ing: Ingredient) -> list[str]:
        """The ingredient's name (and any name in brackets). The search word counts only when it
        adds a word the name doesn't have ("spinach" searched as "palak"); otherwise the name is
        the more specific of the two ("fresh coriander leaves" vs "coriander")."""
        core = _PARENS.sub(" ", ing.name)
        notes = {"optional", "garnish", "for", "to", "taste"}   # "(optional)" is a note, not a name
        terms = [core] + [m for m in _PARENS.findall(ing.name) if set(_tokens(m)) - notes]
        name_words = set(_tokens(ing.name))
        if not set(_tokens(_PARENS.sub(" ", ing.search))) <= name_words:
            terms.append(_PARENS.sub(" ", ing.search))
        return [" ".join(_tokens(t)) for t in terms if _tokens(t)]

    def alias_terms(self, ing: Ingredient) -> list[str]:
        out = []
        for term in self.own_terms(ing):
            padded = f" {term} "
            for key, alts in self.aliases.items():
                k = " ".join(_tokens(key))
                for form in (k, k + "s", k + "es"):
                    if f" {form} " in padded:
                        out += [padded.replace(f" {form} ", f" {' '.join(_tokens(a))} ").strip() for a in alts]
                        break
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


_IMAGE = re.compile(r"https://media-assets\.swiggy\.com/swiggy/image/upload/[A-Za-z0-9/_.,-]+")


def _image(url) -> str | None:
    """Keep a photo only if it's on Swiggy's image host and safe to put in a page as-is."""
    return url if isinstance(url, str) and _IMAGE.fullmatch(url) else None


def _product_image(p: dict) -> str | None:
    """Pack sizes of one product share a photo: use a sibling pack's when this one has none."""
    return next((u for u in (_image(v.get("imageUrl")) for v in p.get("variations") or []) if u), None)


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
            image_url=_image(v.get("imageUrl")) or _product_image(p),
            sku_id=v.get("skuId"),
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


def _match(terms: list[str], o: ProductOption, rules: MatchRules) -> bool:
    return any(name_matches(t, o.name, rules.ignore_words) and not rules.excluded(t, o.name) for t in terms)


def rank(ing: Ingredient, options: list[ProductOption], rules: MatchRules) -> list[ProductOption]:
    own = rules.own_terms(ing)
    aliases = rules.alias_terms(ing)
    scored = []
    for o in options:
        if not o.in_stock or "combo" in o.pack_text.lower():
            continue  # a combo bundles other vegetables
        if ing.unit == "pcs" and o.pack is not None and o.pack.unit == "ml":
            continue  # counted things (apples, eggs) are never sold by volume: that's a drink
        if _match(own, o, rules):
            scored.append((_sort_key(ing, o, False), o))
        elif _match(aliases, o, rules):
            scored.append((_sort_key(ing, o, True), o))
    scored.sort(key=lambda s: s[0])
    return [o for _, o in scored]
