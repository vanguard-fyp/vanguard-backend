"""National hazard watch: MET Malaysia earthquakes and heatwave status by district.

Earthquakes
    ``GET https://api.data.gov.my/weather/warning/earthquake/`` is MET Malaysia's
    earthquake list (felt or not). Each event gives the distance to the nearest
    Malaysian town (``n_distancemas``, e.g. "613km SE Semporna,Sabah") and a
    ``status`` that is "NORMAL" unless MET flags a threat (shown as a tsunami or
    threat flag, never guessed). Events within NEAR_MALAYSIA_KM are marked near.

Heatwave
    MET publishes a heat status per district but no API for it, so it is worked
    out here with MET's own criteria on the daily maximum temperature, held for
    at least three days in a row:
        Level 1 Alert (Waspada)        35 to 37 °C
        Level 2 Heatwave               37 to 40 °C
        Level 3 Extreme heatwave       above 40 °C
    Temperatures are Open-Meteo model values at each district's centre (past two
    days, today and the next two days). Model values at a district centre often
    run lower than a town's weather station, so this is labelled as computed, not
    MET's official status, and it can miss local heat.

Both are context for officers and reports only: they never change a hazard
score, never create an incident and never push to phones. When a feed cannot be
read the result says ``available: False`` ("unknown"), never "none".
"""

from __future__ import annotations

import re
import threading
import time
from datetime import datetime, timedelta
from typing import Any

import httpx

from app.core.logger import logger
from app.services.base import get_myr_now

EARTHQUAKE_URL = "https://api.data.gov.my/weather/warning/earthquake/"
EARTHQUAKE_SOURCE = "MET Malaysia (data.gov.my)"
HEAT_SOURCE = "Computed from Open-Meteo daily maximum temperature using MET's heatwave criteria"
QUAKE_DAYS = 7
NEAR_MALAYSIA_KM = 500.0
QUAKE_CACHE_SECONDS = 15 * 60
HEAT_CACHE_SECONDS = 3 * 60 * 60
FAILED_RETRY_SECONDS = 2 * 60
TIMEOUT_SECONDS = 20.0
CONSECUTIVE_DAYS = 3

# (level, name, lower bound °C), highest first.
HEAT_LEVELS: tuple[tuple[int, str, float], ...] = (
    (3, "Extreme heatwave", 40.0),
    (2, "Heatwave", 37.0),
    (1, "Alert (Waspada)", 35.0),
)

_lock = threading.Lock()
_cache: dict[str, dict[str, Any]] = {
    "quakes": {"at": 0.0, "data": None, "ttl": QUAKE_CACHE_SECONDS},
    "heat": {"at": 0.0, "data": None, "ttl": HEAT_CACHE_SECONDS},
}


def clear_cache() -> None:
    with _lock:
        for entry in _cache.values():
            entry.update(at=0.0, data=None)


def _cached(key: str, load: Any, ok_ttl: float) -> Any:
    now = time.monotonic()
    with _lock:
        entry = _cache[key]
        if entry["at"] and now - entry["at"] < entry["ttl"]:
            return entry["data"]
    data = load()
    with _lock:
        _cache[key].update(at=now, data=data, ttl=ok_ttl if data is not None else FAILED_RETRY_SECONDS)
    return data


# ─── Earthquakes ──────────────────────────────────────────────────────────────

_KM = re.compile(r"^\s*([\d,]+(?:\.\d+)?)\s*km\s+(.*)$", re.IGNORECASE)


def _distance(text: Any) -> tuple[float | None, str | None]:
    """"1,282km SE Semporna,Sabah" -> (1282.0, "SE Semporna, Sabah")."""
    m = _KM.match(str(text or ""))
    if not m:
        return None, (str(text).strip() or None) if text else None
    try:
        km = float(m.group(1).replace(",", ""))
    except ValueError:
        km = None
    return km, re.sub(r",\s*", ", ", m.group(2).strip())


def parse_quakes(payload: Any, now: datetime, days: int = QUAKE_DAYS) -> list[dict[str, Any]]:
    """Events from the last ``days`` days, newest first. Raises ValueError on an unknown shape."""
    if not isinstance(payload, list):
        raise ValueError("expected a list of events")
    since = now.replace(tzinfo=None) - timedelta(days=days)
    out: list[dict[str, Any]] = []
    for e in payload:
        if not isinstance(e, dict) or "localdatetime" not in e:
            raise ValueError("event without localdatetime")
        if e.get("visible") is False:
            continue
        try:
            when = datetime.fromisoformat(str(e["localdatetime"]))
        except ValueError:
            continue
        if when < since:
            continue
        km, from_place = _distance(e.get("n_distancemas"))
        status = str(e.get("status") or "").strip().upper() or None
        try:
            mag = float(e.get("magdefault")) if e.get("magdefault") is not None else None
        except (TypeError, ValueError):
            mag = None
        out.append({
            "time": when.isoformat(),
            "magnitude": mag,
            "magnitude_type": e.get("magtypedefault"),
            "depth_km": e.get("depth"),
            "location": e.get("location_original") or e.get("location"),
            "distance_km": km,
            "nearest_malaysian_town": from_place,
            "near_malaysia": km is not None and km <= NEAR_MALAYSIA_KM,
            "status": status,
            # MET marks threatening events with a status other than NORMAL.
            "threat": bool(status and status != "NORMAL"),
            "lat": e.get("lat"),
            "lng": e.get("lon"),
        })
    out.sort(key=lambda q: q["time"], reverse=True)
    return out


def _load_quakes() -> list[dict[str, Any]] | None:
    try:
        resp = httpx.get(EARTHQUAKE_URL, params={"sort": "-utcdatetime", "limit": 100},
                         timeout=TIMEOUT_SECONDS, follow_redirects=True)
        resp.raise_for_status()
        return parse_quakes(resp.json(), get_myr_now())
    except ValueError as exc:
        logger.error("MET earthquake feed format changed: %s; treated as unavailable", exc)
    except Exception as exc:  # noqa: BLE001 — reported as unavailable
        logger.warning("MET earthquake feed unavailable: %s", exc)
    return None


def earthquakes() -> dict[str, Any]:
    events = _cached("quakes", _load_quakes, QUAKE_CACHE_SECONDS)
    if events is None:
        return {"available": False, "source": EARTHQUAKE_SOURCE, "days": QUAKE_DAYS, "events": []}
    return {
        "available": True,
        "source": EARTHQUAKE_SOURCE,
        "days": QUAKE_DAYS,
        "near_km": NEAR_MALAYSIA_KM,
        "events": events,
        "count": len(events),
        "near_count": sum(1 for q in events if q["near_malaysia"]),
        "threat_count": sum(1 for q in events if q["threat"]),
    }


# ─── Heatwave ─────────────────────────────────────────────────────────────────

def heat_level(max_c: list[float | None]) -> tuple[int, str | None]:
    """Highest MET level whose lower bound is met on CONSECUTIVE_DAYS days in a row."""
    for level, name, lower in HEAT_LEVELS:
        run = 0
        for t in max_c:
            run = run + 1 if t is not None and t >= lower else 0
            if run >= CONSECUTIVE_DAYS:
                return level, name
    return 0, None


def _load_heat() -> list[dict[str, Any]] | None:
    from agent.tools.weather.hazard_data import get_daily_max_temperature_batch
    from app.services.geo import administrative_area_service as aas

    areas = [a for a in aas._cached_areas() if a.get("centroid_lat") is not None and a.get("centroid_lng") is not None]
    if not areas:
        logger.warning("heatwave status: no district centres available")
        return None
    series = get_daily_max_temperature_batch([(float(a["centroid_lat"]), float(a["centroid_lng"])) for a in areas])
    if series is None:
        return None
    out: list[dict[str, Any]] = []
    for area, s in zip(areas, series, strict=False):
        if s is None:
            continue
        level, name = heat_level(s.max_c)
        known = [t for t in s.max_c if t is not None]
        out.append({
            "state": area.get("state"),
            "district": area.get("district"),
            "level": level,
            "level_name": name,
            "peak_c": round(max(known), 1) if known else None,
            "dates": s.dates,
            "max_c": s.max_c,
        })
    return out


def heatwave() -> dict[str, Any]:
    rows = _cached("heat", _load_heat, HEAT_CACHE_SECONDS)
    if rows is None:
        return {"available": False, "source": HEAT_SOURCE, "districts": []}
    hot = sorted((r for r in rows if r["level"] > 0), key=lambda r: (-r["level"], -(r["peak_c"] or 0)))
    return {
        "available": True,
        "source": HEAT_SOURCE,
        "levels": [{"level": lv, "name": n, "from_c": lo} for lv, n, lo in reversed(HEAT_LEVELS)],
        "consecutive_days": CONSECUTIVE_DAYS,
        "checked_districts": len(rows),
        "districts": hot,
        "by_level": {str(lv): sum(1 for r in hot if r["level"] == lv) for lv, _n, _lo in HEAT_LEVELS},
        "hottest": max(rows, key=lambda r: r["peak_c"] or -99, default=None),
    }


def refresh() -> None:
    """Reload both feeds in place (for the background refresher). Readers keep the
    previous values meanwhile; a failed reload keeps them too."""
    for key, load, ttl in (("quakes", _load_quakes, QUAKE_CACHE_SECONDS), ("heat", _load_heat, HEAT_CACHE_SECONDS)):
        data = load()
        if data is not None:
            with _lock:
                _cache[key].update(at=time.monotonic(), data=data, ttl=ttl)


def watch() -> dict[str, Any]:
    """Both feeds, for the console and the national SITREP."""
    return {"earthquakes": earthquakes(), "heatwave": heatwave(), "checked_at": get_myr_now().isoformat()}


__all__ = ["clear_cache", "refresh", "earthquakes", "heat_level", "heatwave", "parse_quakes", "watch",
           "EARTHQUAKE_SOURCE", "HEAT_SOURCE", "HEAT_LEVELS", "NEAR_MALAYSIA_KM"]
