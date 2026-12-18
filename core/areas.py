"""Known areas (config/areas.yaml) -> canonical name and coordinates. The LLM never supplies coordinates."""

from __future__ import annotations

import re
from pathlib import Path

import yaml

AREAS: dict[str, dict] = yaml.safe_load((Path(__file__).resolve().parent.parent / "config" / "areas.yaml").read_text())


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").strip().lower())


_INDEX: dict[str, str] = {}
for _name, _a in AREAS.items():
    _INDEX[_norm(_name)] = _name
    _INDEX[_norm(_name).replace(" ", "")] = _name
    for _al in _a.get("aliases") or []:
        _INDEX[_norm(_al)] = _name
        _INDEX[_norm(_al).replace(" ", "")] = _name


def resolve_area(name: str) -> tuple[str, float, float] | None:
    key = _norm(name)
    hit = _INDEX.get(key) or _INDEX.get(key.replace(" ", ""))
    if not hit:
        return None
    a = AREAS[hit]
    return hit, float(a["lat"]), float(a["lng"])
