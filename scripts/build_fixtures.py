"""Turn raw probe responses (.secrets/probe, gitignored) into small, scrubbed test fixtures.

- Scenes/Dineout were queried with public Indiranagar coordinates: kept, trimmed.
- Food results are around the user's home: area/address/city fields are blanked.
- your_go_to_items is purchase history: NEVER copied. A synthetic go-to fixture is made from
  public search_products results instead.
- get_addresses is never copied.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / ".secrets" / "probe"
OUT = ROOT / "tests" / "fixtures"
DROP = {"imageUrl", "mastheadImageUrls", "menuImages", "menuImageGroups", "terms", "tnc", "offerLogo",
        "amenities", "description"}
BLANK = {"areaName", "restaurant_area", "address", "city", "area", "locality"}


def clean(o, blank=False):
    if isinstance(o, dict):
        return {k: ("REDACTED" if blank and k in BLANK else clean(v, blank)) for k, v in o.items() if k not in DROP}
    if isinstance(o, list):
        return [clean(v, blank) for v in o]
    return o


def load(name):
    return json.loads((RAW / f"{name}.json").read_text())


def save(name, data):
    (OUT / f"{name}.json").write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n")
    print("wrote", name)


def main() -> int:
    if not RAW.exists():
        print("no raw probe data in .secrets/probe", file=sys.stderr)
        return 1
    OUT.mkdir(parents=True, exist_ok=True)
    for n in ["scenes_discover", "scenes_details", "scenes_shows", "dineout_search", "dineout_details"]:
        save(n, clean(load(n)))
    slots = load("dineout_slots")
    slots["slots"] = slots.get("slots", [])[:200]
    save("dineout_slots", clean(slots))
    for n in ["food_search_menu", "food_search_restaurants", "food_menu"]:
        save(n, clean(load(n), blank=True))
    for n in ["im_search_yogurt", "im_search_banana", "im_search_apple", "im_search_dark_chocolate"]:
        save(n, clean(load(n)))
    synthetic = clean(load("im_search_yogurt"))
    save("im_goto_synthetic", {"nextOffset": "", "products": synthetic["products"][:3]})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
