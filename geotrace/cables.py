"""Submarine cable layer, from TeleGeography's public Submarine Cable Map.

Downloaded once and cached in submarine_cables.geojson (coordinates rounded to
keep the map file small). If the download fails the map simply has no cable layer.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Optional

import requests

CABLE_URL = "https://www.submarinecablemap.com/api/v3/cable/cable-geo.json"
CACHE = Path(os.environ.get("GEOTRACE_CABLES", "submarine_cables.geojson"))


def _round(coords, nd=2):
    if isinstance(coords, (int, float)):
        return round(coords, nd)
    return [_round(c, nd) for c in coords]


def load_cables(log=print) -> Optional[dict]:
    if CACHE.exists():
        try:
            return json.loads(CACHE.read_text(encoding="utf-8"))
        except ValueError:
            pass
    try:
        r = requests.get(CABLE_URL, timeout=20)
        r.raise_for_status()
        data = r.json()
    except (requests.RequestException, ValueError) as e:
        log(f"[!] Could not download submarine cable data ({e}); map will skip that layer")
        return None
    for f in data.get("features", []):
        f["geometry"]["coordinates"] = _round(f["geometry"]["coordinates"])
        props = f.get("properties", {})
        f["properties"] = {"name": props.get("name", "cable"), "color": props.get("color", "#3c78d8")}
    try:
        CACHE.write_text(json.dumps(data), encoding="utf-8")
    except OSError:
        pass
    return data
