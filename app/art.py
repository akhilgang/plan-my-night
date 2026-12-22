"""Hand-drawn flat SVG art for the page: one illustration per kind of ingredient, the hero
basket, the "how it works" steps, and the spend split behind the "Where the money goes" bar.
All drawn here, so there are no image licences or external hosts to load from."""
from __future__ import annotations

import re
from dataclasses import dataclass

# Ingredient illustrations, each drawn on a 48 x 48 grid.
_ART: dict[str, str] = {
    "onion": '<path d="M24 11c-2 4-11 9-11 19a11 11 0 0 0 22 0c0-10-9-15-11-19z" fill="#B5517A"/>'
             '<path d="M24 15c-1 5-5 9-5 15M24 15c1 5 5 9 5 15" stroke="#E7A3BF" stroke-width="1.8" '
             'fill="none" stroke-linecap="round"/><path d="M24 11V5" stroke="#5E9E5A" stroke-width="2.6" '
             'stroke-linecap="round"/>',
    "tomato": '<circle cx="24" cy="27" r="14" fill="#E2553F"/><path d="M16 17l8 4 8-4-3 6H19z" fill="#3F8F4E"/>'
              '<path d="M24 21v-7" stroke="#3F8F4E" stroke-width="2.6" stroke-linecap="round"/>'
              '<ellipse cx="18" cy="25" rx="3" ry="4.5" fill="#F08A75"/>',
    "chilli": '<path d="M15 15c4 0 6 3 8 8 3 8 8 13 15 16-9 2-18-3-22-11-2-4-2-9-1-13z" fill="#3E9A4A"/>'
              '<path d="M15 15c-1-3 0-6 3-9" stroke="#2D6B35" stroke-width="2.6" fill="none" '
              'stroke-linecap="round"/><path d="M19 22c1 4 3 7 6 10" stroke="#7CC285" stroke-width="1.8" '
              'fill="none" stroke-linecap="round"/>',
    "garlic": '<path d="M24 12c-3 5-12 8-12 18 0 6 5 9 12 9s12-3 12-9c0-10-9-13-12-18z" fill="#F7F1E6" '
              'stroke="#D9CBB2" stroke-width="1.5"/><path d="M24 15v23M18 23c-2 4-2 10 0 15M30 23c2 4 2 10 0 15" '
              'stroke="#D9CBB2" stroke-width="1.5" fill="none"/><path d="M24 12V6" stroke="#9FB88A" '
              'stroke-width="2.6" stroke-linecap="round"/>',
    "ginger": '<path d="M9 29c0-4 4-6 8-4 1-5 6-7 9-4 2-4 8-4 10 0 4 1 5 6 2 9-1 4-6 6-10 4-3 3-9 3-12 0-4 1-7-1-7-5z" '
              'fill="#D9B26F"/><path d="M20 28c3 1 6 1 9-1" stroke="#B48A45" stroke-width="1.6" fill="none" '
              'stroke-linecap="round"/>',
    "potato": '<ellipse cx="24" cy="26" rx="15" ry="11" transform="rotate(-15 24 26)" fill="#C99A5B"/>'
              '<circle cx="18" cy="25" r="1.5" fill="#8E6534"/><circle cx="27" cy="21" r="1.5" fill="#8E6534"/>'
              '<circle cx="29" cy="30" r="1.5" fill="#8E6534"/>',
    "carrot": '<path d="M29 14l6 6-21 20c-1 1-3-1-2-2z" fill="#EE8A2E"/><path d="M21 27l3 2M17 32l3 2M26 22l2 2" '
              'stroke="#C9661A" stroke-width="1.6" stroke-linecap="round"/><path d="M33 16c1-4 4-8 8-9-1 4-4 8-8 9z'
              'M33 16c4-1 8 0 10 3-4 1-8 0-10-3z" fill="#4FA35B"/>',
    "leaf": '<path d="M11 37C11 21 21 10 38 10c0 16-10 27-27 27z" fill="#4FA35B"/><path d="M11 37L31 17M20 28h7'
            'M24 24v-6" stroke="#2F7A3E" stroke-width="1.8" stroke-linecap="round"/>',
    "capsicum": '<path d="M13 23c0-6 4-9 11-9s11 3 11 9v7c0 7-4 10-11 10s-11-3-11-10z" fill="#3F9B4C"/>'
                '<path d="M24 15v24" stroke="#2F7A3E" stroke-width="1.6"/><path d="M24 14c0-4 2-6 5-7" '
                'stroke="#2D6B35" stroke-width="2.6" fill="none" stroke-linecap="round"/>',
    "peas": '<path d="M8 30c6-10 26-16 33-12-4 10-24 17-33 12z" fill="#5DAE55"/><circle cx="17" cy="27" r="3.4" '
            'fill="#A7DB8B"/><circle cx="24" cy="24.5" r="3.4" fill="#A7DB8B"/><circle cx="31" cy="22" r="3.4" '
            'fill="#A7DB8B"/>',
    "banana": '<path d="M10 15c2 14 12 23 29 19-2 4-8 7-15 6C14 39 7 28 10 15z" fill="#F5CB3B"/>'
              '<path d="M13 20c3 9 10 15 20 15" stroke="#E0AE1E" stroke-width="1.6" fill="none"/>'
              '<path d="M10 15l-1-5" stroke="#7A6022" stroke-width="2.6" stroke-linecap="round"/>',
    "apple": '<path d="M24 17c-4-3-13-2-13 9 0 8 6 14 10 14 2 0 2-1 3-1s1 1 3 1c4 0 10-6 10-14 0-11-9-12-13-9z" '
             'fill="#D94A43"/><path d="M24 17c0-4 1-7 3-9" stroke="#6B4A2B" stroke-width="2.2" '
             'stroke-linecap="round" fill="none"/><path d="M26 12c3-3 7-3 9-1-3 3-6 3-9 1z" fill="#4FA35B"/>'
             '<ellipse cx="17" cy="25" rx="2.5" ry="4" fill="#EC7B73"/>',
    "lemon": '<path d="M8 24c3-8 9-12 16-12s13 4 16 12c-3 8-9 12-16 12S11 32 8 24z" fill="#F4D53A"/>'
             '<ellipse cx="19" cy="21" rx="4" ry="2.4" fill="#FBE98E"/>',
    "milk": '<path d="M8 22h32c0 10-7 17-16 17S8 32 8 22z" fill="#6B9AD6"/><ellipse cx="24" cy="22" rx="16" ry="4.5" '
            'fill="#FFFFFF" stroke="#D5E2F2" stroke-width="1.5"/><path d="M14 29c2 3 5 5 8 5" stroke="#9DBDE6" '
            'stroke-width="1.8" fill="none" stroke-linecap="round"/>',
    "cheese": '<path d="M10 20l14-7 14 7v14l-14 7-14-7z" fill="#FBE7B0"/><path d="M10 20l14 7 14-7M24 27v14" '
              'stroke="#E2C579" stroke-width="1.6" fill="none" stroke-linejoin="round"/>',
    "butter": '<rect x="7" y="31" width="34" height="6" rx="3" fill="#D8E3EA"/><rect x="12" y="18" width="24" '
              'height="14" rx="2.5" fill="#F7D774"/><path d="M12 23h24" stroke="#E9BF3F" stroke-width="1.6"/>',
    "egg": '<path d="M24 9c-7 0-12 11-12 18a12 12 0 0 0 24 0c0-7-5-18-12-18z" fill="#FFF6E5" stroke="#E8D6B5" '
           'stroke-width="1.5"/><ellipse cx="19.5" cy="22" rx="2.6" ry="4" fill="#FFFFFF"/>',
    "chicken": '<path d="M29 11c6 0 10 5 9 11-1 7-8 9-13 8l-6 6c1 2 0 4-2 4s-3-1-3-3c-2 0-3-1-3-3s2-3 4-2l6-6'
               'c-1-5 2-15 8-15z" fill="#C9773A"/><path d="M27 16c3 0 5 2 5 5" stroke="#E5A26B" stroke-width="1.8" '
               'fill="none" stroke-linecap="round"/>',
    "grain": '<path d="M14 16c2-3 18-3 20 0l3 19c0 5-26 5-26 0z" fill="#E9D9B8"/><path d="M15 16c3 2 15 2 18 0" '
             'stroke="#C9B48A" stroke-width="2" fill="none"/><g fill="#FFFDF6"><ellipse cx="19" cy="27" rx="1.4" '
             'ry="2.6" transform="rotate(25 19 27)"/><ellipse cx="25" cy="31" rx="1.4" ry="2.6" '
             'transform="rotate(-20 25 31)"/><ellipse cx="29" cy="25" rx="1.4" ry="2.6" '
             'transform="rotate(15 29 25)"/></g>',
    "lentil": '<path d="M8 24h32c0 9-7 15-16 15S8 33 8 24z" fill="#A86B3C"/><g fill="#F2B33D">'
              '<circle cx="14" cy="22" r="2.6"/><circle cx="20" cy="20.5" r="2.6"/><circle cx="26" cy="20.5" r="2.6"/>'
              '<circle cx="32" cy="21" r="2.6"/><circle cx="17" cy="24" r="2.4"/><circle cx="23" cy="23.5" r="2.4"/>'
              '<circle cx="29" cy="23.5" r="2.4"/><circle cx="35" cy="23.5" r="2.2"/></g>',
    "bread": '<path d="M8 31c0-9 7-14 16-14s16 5 16 14v4H8z" fill="#D9A15B"/><path d="M16 23l2 4M24 21v5M32 23l-2 4" '
             'stroke="#B57F3C" stroke-width="2" stroke-linecap="round"/>',
    "nut": '<g fill="#D7A86E"><circle cx="19" cy="18" r="8"/><circle cx="29" cy="30" r="8"/>'
           '<path d="M14 24l10-10 10 10-10 10z"/></g><path d="M17 15l2 2M27 28l2 2M22 23l2 2" stroke="#B5844A" '
           'stroke-width="1.6" stroke-linecap="round"/>',
    "jar": '<rect x="15" y="9" width="18" height="6" rx="2" fill="#B8432F"/><rect x="13" y="15" width="22" height="25" '
           'rx="5" fill="#F0A64A"/><rect x="17" y="22" width="14" height="10" rx="2" fill="#FFF3DD"/>',
    "bottle": '<rect x="21" y="6" width="6" height="6" rx="1.5" fill="#2F6E4F"/><path d="M20 12h8l3 7v18a3 3 0 0 1-3 3'
              'h-8a3 3 0 0 1-3-3V19z" fill="#E8C34A"/><rect x="18" y="24" width="12" height="8" rx="2" fill="#FFF7DF"/>',
    "bag": '<path d="M12 17h24l-2 22H14z" fill="#9FC7B0"/><path d="M18 17v-3a6 6 0 0 1 12 0v3" stroke="#1F6F50" '
           'stroke-width="2.6" fill="none"/>',
}

# What the product *is* beats what's in its name ("ginger garlic paste" is a jar), so these come first.
_KINDS: list[tuple[str, tuple[str, ...]]] = [
    ("jar", ("powder", "masala", "paste", "salt", "sugar", "seeds", "seed", "turmeric", "spice", "jeera",
             "pepper", "cinnamon", "cardamom", "bay", "hing")),
    ("bottle", ("oil", "sauce", "vinegar", "ketchup")),
    ("onion", ("onion",)), ("tomato", ("tomato",)), ("chilli", ("chilli", "chili", "chilly", "mirchi")),
    ("garlic", ("garlic",)), ("ginger", ("ginger",)), ("potato", ("potato", "aloo")), ("carrot", ("carrot",)),
    ("capsicum", ("capsicum",)), ("peas", ("peas", "pea", "matar")),
    ("leaf", ("spinach", "palak", "coriander", "cilantro", "mint", "methi", "curry", "lettuce", "greens",
              "dhania", "leaves")),
    ("banana", ("banana",)), ("apple", ("apple",)), ("lemon", ("lemon", "lime", "nimbu")),
    ("cheese", ("paneer", "cheese", "tofu")), ("butter", ("butter", "ghee")),
    ("milk", ("milk", "curd", "dahi", "yogurt", "yoghurt", "cream")),
    ("egg", ("egg", "eggs")), ("chicken", ("chicken", "mutton", "fish", "prawn", "prawns", "meat", "keema")),
    ("lentil", ("dal", "daal", "moong", "toor", "masoor", "urad", "rajma", "chana", "chickpeas", "lentils")),
    ("grain", ("rice", "poha", "atta", "flour", "maida", "rava", "suji", "oats", "noodles", "pasta", "vermicelli")),
    ("bread", ("bread", "pav", "bun", "buns", "roti", "naan")),
    ("nut", ("peanut", "peanuts", "cashew", "cashews", "almond", "almonds", "nuts")),
]

_CATEGORY_OF = {
    **dict.fromkeys(("onion", "tomato", "chilli", "garlic", "ginger", "potato", "carrot", "capsicum", "peas",
                     "leaf", "banana", "apple", "lemon"), "Vegetables & fruit"),
    **dict.fromkeys(("milk", "cheese", "butter"), "Dairy"),
    **dict.fromkeys(("grain", "lentil", "bread"), "Grains & dal"),
    **dict.fromkeys(("egg", "chicken"), "Eggs & meat"),
}
# Fixed categorical order; slots 1-5 of the validated reference palette (colour follows the category).
CATEGORIES = [("Vegetables & fruit", "#257de0"), ("Dairy", "#f47230"), ("Grains & dal", "#00b894"),
              ("Eggs & meat", "#f2a600"), ("Pantry & other", "#ee7fac")]
_COLOR = dict(CATEGORIES)


def _words(name: str) -> list[str]:
    return re.findall(r"[a-z]+", name.lower())


def icon_kind(name: str) -> str:
    words = _words(name)
    plural = {w[:-1] for w in words if w.endswith("s")} | {w[:-2] for w in words if w.endswith("es")}
    have = set(words) | plural
    return next((kind for kind, keys in _KINDS if have & set(keys)), "bag")


def category(name: str) -> str:
    return _CATEGORY_OF.get(icon_kind(name), "Pantry & other")


def category_color(name: str) -> str:
    return _COLOR[category(name)]


def ingredient_svg(name: str, size: int = 34) -> str:
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 48 48" width="{size}" height="{size}" '
            f'aria-hidden="true">{_ART[icon_kind(name)]}</svg>')


@dataclass
class Slice:
    name: str
    amount: float
    share: float
    color: str


def spend_split(lines: list[tuple[str, float]]) -> list[Slice]:
    """(ingredient name, rupees) -> one slice per category, in the fixed order, empty ones dropped."""
    totals = {c: 0.0 for c, _ in CATEGORIES}
    for name, amount in lines:
        totals[category(name)] += amount
    whole = sum(totals.values())
    if whole <= 0:
        return []
    return [Slice(c, totals[c], totals[c] / whole, col) for c, col in CATEGORIES if totals[c] > 0]


def _place(kind: str, x: float, y: float, s: float, rotate: float = 0) -> str:
    rot = f" rotate({rotate} 24 24)" if rotate else ""
    return f'<g transform="translate({x} {y}) scale({s}){rot}">{_ART[kind]}</g>'


_SVG = 'xmlns="http://www.w3.org/2000/svg" aria-hidden="true"'

EMBLEM = (f'<svg {_SVG} viewBox="0 0 48 48" width="34" height="34">'
          '<path d="M18 15c0-3 3-3 3-6M26 15c0-3 3-3 3-6" stroke="#FFFFFF" stroke-width="2.2" fill="none" '
          'stroke-linecap="round" opacity=".9"/><rect x="8" y="19" width="32" height="4.5" rx="2.2" fill="#154D38"/>'
          '<path d="M10 23h28v7a10 10 0 0 1-10 10h-8a10 10 0 0 1-10-10z" fill="#1F6F50"/>'
          '<path d="M5 26h5M38 26h5" stroke="#154D38" stroke-width="3" stroke-linecap="round"/></svg>')

# A grocery bag of the things the app prices most: greens, carrot, pav, tomato, onion.
HERO = (f'<svg {_SVG} viewBox="0 0 200 150" width="200" height="150">'
        '<ellipse cx="100" cy="143" rx="78" ry="6" fill="#0F3A2A" opacity=".35"/>'
        + _place("leaf", 46, 6, 1.5, -10) + _place("carrot", 92, -4, 1.6) + _place("bread", 100, 22, 1.35, 12)
        + '<path d="M38 62h124l-12 80H50z" fill="#F6E7C8"/><path d="M38 62h124v13H38z" fill="#EBD3A6"/>'
          '<circle cx="100" cy="106" r="15" fill="#1F6F50"/><path d="M93 106l5 5 9-10" stroke="#FFFFFF" '
          'stroke-width="3.2" fill="none" stroke-linecap="round" stroke-linejoin="round"/>'
        + _place("tomato", 8, 86, 1.25) + _place("onion", 148, 84, 1.15) + _place("egg", 172, 104, .75, 15)
        + "</svg>")

STEPS = [
    # 1. name a dish
    f'<svg {_SVG} viewBox="0 0 120 90" width="120" height="90"><path d="M14 12h92a8 8 0 0 1 8 8v38a8 8 0 0 1-8 8'
    'H46l-14 14v-14H14a8 8 0 0 1-8-8V20a8 8 0 0 1 8-8z" fill="#FFF3E0"/>'
    '<g transform="translate(36 13) scale(1)">'
    '<circle cx="24" cy="24" r="22" fill="#F2A33A"/></g>' + f'<g transform="translate(40 16) scale(.83)">'
    + EMBLEM.split(">", 1)[1].rsplit("</svg>", 1)[0] + "</g></svg>",
    # 2. ingredients listed
    f'<svg {_SVG} viewBox="0 0 120 90" width="120" height="90"><rect x="24" y="6" width="72" height="80" rx="8" '
    'fill="#FFFFFF" stroke="#E8E0D3" stroke-width="2"/><rect x="46" y="2" width="28" height="10" rx="4" '
    'fill="#1F6F50"/>'
    + "".join(_place(k, 30, 16 + 22 * i, .42) + f'<rect x="54" y="{24 + 22 * i}" width="{w}" height="5" rx="2.5" '
              'fill="#E8E0D3"/>' for i, (k, w) in enumerate([("tomato", 30), ("onion", 24), ("cheese", 34)]))
    + "</svg>",
    # 3. priced cart
    f'<svg {_SVG} viewBox="0 0 120 90" width="120" height="90">'
    + _place("bread", 38, 14, .9) + _place("tomato", 58, 16, .8) + _place("milk", 20, 20, .8)
    + '<path d="M8 18h12l10 44h58l10-30H26" stroke="#1F6F50" stroke-width="5" fill="none" stroke-linecap="round" '
      'stroke-linejoin="round"/><circle cx="38" cy="76" r="6" fill="#1F6F50"/><circle cx="80" cy="76" r="6" '
      'fill="#1F6F50"/><circle cx="100" cy="20" r="14" fill="#F2A33A"/><text x="100" y="26" text-anchor="middle" '
      'font-size="17" font-weight="700" fill="#FFFFFF" font-family="sans-serif">₹</text></svg>',
]


_UPLOAD = "/swiggy/image/upload/"
# ~1.6 KB WebP instead of a ~26 KB PNG: resized and padded on Swiggy's side (2x for a 48 px tile).
_THUMB = "fl_lossy,f_auto,q_auto,w_96,h_96,c_pad,b_white/"


def thumb_url(url: str | None) -> str | None:
    if not url or _UPLOAD not in url:
        return None
    head, tail = url.split(_UPLOAD, 1)
    return f"{head}{_UPLOAD}{_THUMB}{tail}"
