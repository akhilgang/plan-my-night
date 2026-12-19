"""Dish request -> ingredient list.

Order: a typed list is used as-is; otherwise Groq (one JSON request) when a key is
set, falling back to the built-in recipe book. Quantities are suggestions.
"""
from __future__ import annotations

import difflib
import math
import re
from dataclasses import dataclass
from pathlib import Path

import yaml
from pydantic import ValidationError

from recipe_cart.llm import LLMUnavailable
from recipe_cart.schemas import DishRequest, Ingredient

_CONFIG = Path(__file__).resolve().parent.parent / "config"
SERVINGS_DEFAULT, SERVINGS_MAX, MAX_ITEMS = 2, 12, 10


class DishNotFound(LookupError):
    pass


_SERVES = re.compile(r"\bfor\s+(\d+)(?:\s*(?:people|persons|ppl|servings))?\b", re.I)
_BUDGET = re.compile(r"\b(?:under|below|within|budget)\s*(?:of\s*)?(?:₹|rs\.?|inr)?\s*(\d[\d,]*)", re.I)


def parse_request(text: str) -> tuple[str, int, float | None]:
    servings, budget = SERVINGS_DEFAULT, None
    if m := _SERVES.search(text):
        servings = max(1, min(int(m.group(1)), SERVINGS_MAX))
        text = text[:m.start()] + text[m.end():]
    if m := _BUDGET.search(text):
        budget = float(m.group(1).replace(",", ""))
        text = text[:m.start()] + text[m.end():]
    dish = " ".join(re.sub(r"[^\w\s'-]", " ", text).lower().split())
    return dish, servings, budget


_TYPED = re.compile(r"^(.*?)\s*(?:(\d+(?:\.\d+)?)\s*(kg|g|gm|ml|l|ltr|pcs|pc|pieces)?)?$", re.I)
_TYPED_UNITS = {"kg": ("g", 1000), "g": ("g", 1), "gm": ("g", 1), "ml": ("ml", 1),
                "l": ("ml", 1000), "ltr": ("ml", 1000), "pcs": ("pcs", 1), "pc": ("pcs", 1),
                "pieces": ("pcs", 1)}


def parse_typed(text: str) -> list[Ingredient]:
    """One item per line or comma: "paneer 400 g", "eggs 6", "butter"."""
    out = []
    for part in re.split(r"[\n,]+", text):
        part = part.strip()
        if not part:
            continue
        m = _TYPED.match(part)
        name, qty, unit = m.group(1), m.group(2), (m.group(3) or "pcs").lower()
        u, mult = _TYPED_UNITS[unit]
        out.append(Ingredient(name=name or part, qty=float(qty or 1) * mult, unit=u))
    return out


@dataclass
class RecipeBook:
    recipes: dict

    @classmethod
    def load(cls, path: Path = _CONFIG / "recipes.yaml") -> "RecipeBook":
        return cls(yaml.safe_load(path.read_text()))

    def names(self) -> list[str]:
        return list(self.recipes)

    def get(self, dish: str, servings: int) -> DishRequest | None:
        key = " ".join(dish.lower().split())
        if key not in self.recipes:
            close = difflib.get_close_matches(key, self.recipes, n=1, cutoff=0.8)
            if not close:
                return None
            key = close[0]
        r = self.recipes[key]
        scale = servings / r["serves"]
        items = []
        for name, qty, unit, *rest in r["items"]:
            q = qty * scale
            q = math.ceil(q) if unit == "pcs" else round(q, 1)
            items.append(Ingredient(name=name, qty=q, unit=unit,
                                    search=rest[0] if rest else "",
                                    optional=bool(rest[1]) if len(rest) > 1 else False))
        return DishRequest(dish=key, servings=servings, items=items, source="recipe_book")


def _pantry(path: Path = _CONFIG / "pantry.yaml") -> set[str]:
    return {" ".join(p.lower().split()) for p in yaml.safe_load(path.read_text())}


def split_pantry(items: list[Ingredient], include_pantry: bool = False):
    if include_pantry:
        return items, []
    pantry = _pantry()
    buy = [i for i in items if i.name not in pantry]
    return buy, [i for i in items if i.name in pantry]


SYSTEM = (
    "Turn a dish request into a grocery list for an Indian quick-commerce app. Return JSON "
    '{"dish": str, "servings": int, "items": [{"name": str, "search": str, "qty": number, '
    '"unit": "g|ml|pcs", "optional": bool}]}. "search" is a short product search term '
    '(e.g. "paneer", "fresh cream"). Mark garnishes optional. Skip water. '
    "Use typical home quantities for the servings asked."
)


def _from_groq(out: dict, dish: str, servings: int) -> DishRequest | None:
    raw = out.get("items") if isinstance(out, dict) else None
    if not isinstance(raw, list):
        return None
    items = []
    for r in raw:
        try:
            items.append(Ingredient(**r))
        except (ValidationError, TypeError):
            continue
    if not items:
        return None
    return DishRequest(dish=dish, servings=servings, items=items, source="groq")


def _cap(req: DishRequest, max_items: int) -> DishRequest:
    if len(req.items) > max_items:
        pantry = _pantry()  # pantry items go first: they're skipped anyway
        req.items = sorted(req.items, key=lambda i: (i.name in pantry, i.optional))[:max_items]
    return req


async def ingredients_for(text: str, groq=None, models: list[str] | None = None,
                          book: RecipeBook | None = None, max_items: int = MAX_ITEMS) -> DishRequest:
    dish, servings, _ = parse_request(text)
    if groq is not None and models:
        try:
            out = await groq.complete_json(models, SYSTEM, f"{dish} for {servings}", max_tokens=1200)
            if req := _from_groq(out, dish, servings):
                return _cap(req, max_items)
        except LLMUnavailable:
            pass
    book = book or RecipeBook.load()
    if req := book.get(dish, servings):
        return _cap(req, max_items)
    raise DishNotFound(f"'{dish}' isn't in the recipe book; set GROQ_API_KEY or type the ingredients")
