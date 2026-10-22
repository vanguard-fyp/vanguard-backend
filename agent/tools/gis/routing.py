"""OSRM driving-route lookup (agent-only external integration)."""

from __future__ import annotations

import threading
import time

import httpx

from app.core.logger import logger
from agent.tools.gis.types import RouteData

_OSRM_BASE_URL = "https://router.project-osrm.org/route/v1/driving"
_HTTP_TIMEOUT = 10.0

# Successful routes are reused for a few minutes (~10 m key precision): the
# planner's shelter / medical / medicine tabs route to many of the same
# hospitals and clinics. Failures are never cached.
_CACHE_SECONDS = 600.0
_cache: dict[tuple[float, float, float, float], tuple[float, RouteData]] = {}
_cache_lock = threading.Lock()


def get_route(
    origin: tuple[float, float], dest: tuple[float, float]
) -> RouteData | None:
    """Fetch a driving route from the OSRM public API (briefly cached).

    ``origin``/``dest`` are ``(lat, lng)`` tuples. Returns RouteData or None on
    any failure (network error, timeout, non-OK status, unroutable). Never raises.
    """
    key = (
        round(origin[0], 4),
        round(origin[1], 4),
        round(dest[0], 4),
        round(dest[1], 4),
    )
    now = time.monotonic()
    with _cache_lock:
        hit = _cache.get(key)
    if hit and hit[0] > now:
        return hit[1]

    result = _fetch_route(origin, dest)
    if result is not None:
        with _cache_lock:
            if len(_cache) > 2000:
                _cache.clear()
            _cache[key] = (now + _CACHE_SECONDS, result)
    return result


def _fetch_route(
    origin: tuple[float, float], dest: tuple[float, float]
) -> RouteData | None:
    """Uncached OSRM request behind :func:`get_route`."""
    lat1, lng1 = origin
    lat2, lng2 = dest
    url = f"{_OSRM_BASE_URL}/{lng1},{lat1};{lng2},{lat2}"
    params = {"overview": "full", "geometries": "geojson"}

    try:
        resp = httpx.get(url, params=params, timeout=_HTTP_TIMEOUT)
        resp.raise_for_status()
        data = resp.json()
    except (httpx.HTTPError, ValueError) as exc:
        logger.warning("get_route: OSRM request failed (%s): %s", url, exc)
        return None

    if data.get("code") != "Ok":
        logger.warning("get_route: OSRM returned code=%s for %s", data.get("code"), url)
        return None

    routes = data.get("routes") or []
    if not routes:
        logger.warning("get_route: OSRM returned no routes for %s", url)
        return None

    route = routes[0]
    try:
        distance_m = float(route["distance"])
        duration_s = float(route["duration"])
        coords = route["geometry"]["coordinates"]
    except (KeyError, TypeError, ValueError) as exc:
        logger.warning("get_route: malformed OSRM payload: %s", exc)
        return None

    points: list[list[float]] = [
        [float(pair[0]), float(pair[1])]
        for pair in coords
        if isinstance(pair, (list, tuple)) and len(pair) >= 2
    ]

    return RouteData(
        distance_km=distance_m / 1000.0,
        duration_min=duration_s / 60.0,
        points=points,
    )


__all__ = ["get_route"]
