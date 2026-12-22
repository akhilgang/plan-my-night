"""Instamart pack sizes: parse `quantityDescription` and count packs for a quantity.

Units are normalised to g, ml or pcs. A text we can't read ("1 Combo", "1 Large")
parses to None and the caller flags the line instead of guessing.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass

_UNITS = {
    "g": ("g", 1), "gm": ("g", 1), "gms": ("g", 1), "kg": ("g", 1000),
    "ml": ("ml", 1), "l": ("ml", 1000), "ltr": ("ml", 1000), "litre": ("ml", 1000),
    "pc": ("pcs", 1), "pcs": ("pcs", 1), "piece": ("pcs", 1), "pieces": ("pcs", 1),
}
_AMOUNT = r"(\d+(?:\.\d+)?)\s*([a-z]+)"
_MAIN = re.compile(rf"^\s*{_AMOUNT}\s*(?:x\s*(\d+))?", re.I)
_PAREN = re.compile(rf"\(\s*(?:approx\.?\s*)?{_AMOUNT}\s*\)", re.I)


@dataclass(frozen=True)
class Pack:
    unit: str      # g | ml | pcs
    size: float    # per item, in unit
    count: int     # items in the bundle sold as one pack ("85 g x 6" -> 6)

    @property
    def total(self) -> float:
        return self.size * self.count


def _unit(amount: str, word: str):
    u = _UNITS.get(word.lower())
    return (u[0], float(amount) * u[1]) if u else None


def parse_pack(text: str | None) -> Pack | None:
    if not text:
        return None
    # A weight in brackets ("1 pc (approx 500 g)") is the useful number.
    paren = _PAREN.search(text)
    if paren and (u := _unit(*paren.groups())) and u[0] != "pcs":
        return Pack(u[0], u[1], 1)
    m = _MAIN.match(text)
    if not m or not (u := _unit(m.group(1), m.group(2))):
        return None
    return Pack(u[0], u[1], int(m.group(3) or 1))


def packs_needed(pack: Pack | None, qty: float, unit: str,
                 max_quantity: int | None = None) -> int | None:
    """Fewest packs covering qty; None when the units can't be compared."""
    if pack is None or pack.total <= 0:
        return None
    if pack.unit != unit and {pack.unit, unit} != {"g", "ml"}:  # 1 ml ≈ 1 g is fine for cooking
        return None
    n = max(1, math.ceil(qty / pack.total - 1e-9))
    return min(n, max_quantity) if max_quantity else n
