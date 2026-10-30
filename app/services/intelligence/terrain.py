"""Ground slope around a point, for the landslide rule.

Elevation comes from the Open-Meteo Elevation API (Copernicus 90 m terrain
model). The slope at a point is the steepest of four directions: the height
change to points ``STEP_M`` north, east, south and west, over that distance.
A 90 m model smooths cliffs, so this is the slope of the hillside, not of a
single cut; it is still a far better hill test than "the centre is above
150 m", which passed flat plateaus and failed steep low hills.

Terrain does not change, so each point is fetched once and kept in memory and
``.cache/terrain.json``. Points that could not be fetched return ``None`` and the
caller falls back to the old elevation test (and says so).
"""

from __future__ import annotations

import json
import math
import threading
from pathlib import Path
from typing import Any

import httpx

from app.core.logger import logger

VERSION = 1
ELEVATION_URL = "https://api.open-meteo.com/v1/elevation"
STEP_M = 250.0
POINTS_PER_REQUEST = 20  # 5 coordinates each: within the API's 100 per request
TIMEOUT_SECONDS = 20.0
CACHE_FILE = Path(__file__).resolve().parents[3] / ".cache" / "terrain.json"

_lock = threading.Lock()
_store: dict[str, float] = {}
_loaded = False


def _key(lat: float, lng: float) -> str:
    return f"{lat:.4f},{lng:.4f}"


def _ring(lat: float, lng: float) -> list[tuple[float, float]]:
    """The point, then STEP_M north, east, south and west of it."""
    dlat = STEP_M / 111_320.0
    dlng = STEP_M / (111_320.0 * max(math.cos(math.radians(lat)), 0.01))
    return [(lat, lng), (lat + dlat, lng), (lat, lng + dlng), (lat - dlat, lng), (lat, lng - dlng)]


def slope_from(heights: list[float]) -> float:
    """Steepest slope in degrees from [centre, n, e, s, w] heights."""
    centre = heights[0]
    return round(max(math.degrees(math.atan(abs(h - centre) / STEP_M)) for h in heights[1:]), 1)


def _fetch_elevations(coords: list[tuple[float, float]]) -> list[float] | None:
    try:
        r = httpx.get(ELEVATION_URL, params={
            "latitude": ",".join(f"{c[0]:.5f}" for c in coords), "longitude": ",".join(f"{c[1]:.5f}" for c in coords),
        }, timeout=TIMEOUT_SECONDS)
        r.raise_for_status()
        heights = r.json().get("elevation") or []
        return [float(h) for h in heights] if len(heights) == len(coords) else None
    except Exception as exc:  # noqa: BLE001 — the elevation fallback is used
        logger.warning("terrain: elevation request failed: %s", exc)
        return None


def _load() -> None:
    global _loaded
    if _loaded:
        return
    _loaded = True
    try:
        data = json.loads(CACHE_FILE.read_text(encoding="utf-8"))
        if data.get("version") == VERSION:
            _store.update(data.get("slopes") or {})
    except FileNotFoundError:
        pass
    except Exception as exc:  # noqa: BLE001
        logger.warning("terrain cache unreadable, rebuilding: %s", exc)


def _save() -> None:
    try:
        CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = CACHE_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps({"version": VERSION, "slopes": _store}, separators=(",", ":")), encoding="utf-8")
        tmp.replace(CACHE_FILE)
    except Exception as exc:  # noqa: BLE001
        logger.warning("terrain cache not saved: %s", exc)


def slopes(points: list[tuple[float, float]]) -> list[float | None]:
    """Slope in degrees at each point (None where it could not be measured). Never raises."""
    with _lock:
        _load()
        missing = list(dict.fromkeys(_key(*p) for p in points if _key(*p) not in _store))
    if missing:
        fetched: dict[str, float] = {}
        for i in range(0, len(missing), POINTS_PER_REQUEST):
            chunk = missing[i:i + POINTS_PER_REQUEST]
            coords = [c for k in chunk for c in _ring(*map(float, k.split(",")))]
            heights = _fetch_elevations(coords)
            if heights is None:
                break  # try the rest on a later scan
            for j, k in enumerate(chunk):
                fetched[k] = slope_from(heights[5 * j:5 * j + 5])
        if fetched:
            with _lock:
                _store.update(fetched)
                _save()
    with _lock:
        return [_store.get(_key(*p)) for p in points]


__all__ = ["slope_from", "slopes", "STEP_M"]
