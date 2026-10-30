"""Administrative-area reference reads: districts, population, point resolution.

Backed by the administrative_areas table (synced from DOSM population +
PLANMalaysia boundaries). All data access is owned here; the agent prediction
path calls these instead of carrying a static centroid list.

Resolution is pure Python: nearest-centroid always works; point-in-polygon is
used when a district's GeoJSON geometry is present (bbox pre-filter first).
"""

from __future__ import annotations

import threading
import time
from math import asin, cos, radians, sin, sqrt
from typing import Any

from fastapi import HTTPException

from app.core.logger import logger
from app.services.base import require_supabase

_EARTH_RADIUS_KM = 6371.0088


def _haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    d_phi = radians(lat2 - lat1)
    d_lambda = radians(lng2 - lng1)
    a = (
        sin(d_phi / 2.0) ** 2
        + cos(radians(lat1)) * cos(radians(lat2)) * sin(d_lambda / 2.0) ** 2
    )
    return 2.0 * _EARTH_RADIUS_KM * asin(sqrt(min(1.0, max(0.0, a))))


_SUMMARY_COLUMNS = (
    "id, state, district, state_code, district_code, population, population_year, "
    "centroid_lat, centroid_lng, bbox, source"
)


def list_administrative_areas(include_geometry: bool = True) -> list[dict[str, Any]]:
    """Return administrative_areas rows (ordered state, district). 500 on DB failure.

    ``include_geometry=False`` omits the boundary polygons for UI pickers.
    """
    supabase = require_supabase()
    try:
        columns = "*" if include_geometry else _SUMMARY_COLUMNS
        res = (
            supabase.table("administrative_areas")
            .select(columns)
            .order("state")
            .order("district")
            .execute()
        )
        data = res.data or []
        # An error body (a dict) would otherwise become a list of its key names.
        if not isinstance(data, list) or any(not isinstance(r, dict) for r in data):
            raise ValueError(f"unexpected administrative_areas response: {type(data).__name__}")
        return list(data)
    except Exception as e:
        logger.error(f"administrative_areas list error: {e}")
        raise HTTPException(status_code=500, detail=str(e)) from e


_AREA_RETRY_SECONDS = 30.0
_area_cache: dict[str, Any] = {"rows": (), "failed_at": 0.0}
_area_lock = threading.Lock()


def _cached_areas() -> tuple[dict[str, Any], ...]:
    """Process-cached snapshot of all areas (reference data changes rarely).

    A successful load is kept until clear_area_cache(). A failed or empty load
    is NOT kept: it is retried after _AREA_RETRY_SECONDS, so a transient DB
    error (or the table being reseeded) does not leave location lookups
    "unavailable" until the server restarts. Returns () while unavailable, so
    callers degrade gracefully.
    """
    rows: tuple[dict[str, Any], ...] = _area_cache["rows"]
    if rows:
        return rows
    with _area_lock:
        cached: tuple[dict[str, Any], ...] = _area_cache["rows"]
        if cached:
            return cached
        if time.monotonic() - _area_cache["failed_at"] < _AREA_RETRY_SECONDS and _area_cache["failed_at"]:
            return ()
        try:
            loaded = tuple(list_administrative_areas())
        except HTTPException as e:
            logger.warning(f"administrative_areas load failed (retry in {_AREA_RETRY_SECONDS:.0f}s): {e.detail}")
            _area_cache["failed_at"] = time.monotonic()
            return ()
        if not loaded:
            logger.warning("administrative_areas is empty; location lookups unavailable until it is populated")
            _area_cache["failed_at"] = time.monotonic()
            return ()
        _area_cache["rows"], _area_cache["failed_at"] = loaded, 0.0
        return loaded


_name_cache: dict[str, Any] = {"names": {}, "failed_at": 0.0}
# Its own lock: the full polygon load (startup, slow) must never block name lookups.
_name_lock = threading.Lock()


def area_district_name(area_id: Any) -> str | None:
    """District name for an area id, from a small cached id->name map.

    List views only need the name, so this loads the summary columns (no
    boundary polygons, which are large and slow to download). Uses the full
    snapshot when it is already loaded."""
    key = str(area_id)
    full = _area_cache["rows"]
    if full:
        return next((str(a["district"]) for a in full if str(a.get("id")) == key and a.get("district") is not None), None)
    names = _name_cache["names"]
    if not names:
        with _name_lock:
            names = _name_cache["names"]
            failed = _name_cache["failed_at"]
            if not names and not (failed and time.monotonic() - failed < _AREA_RETRY_SECONDS):
                try:
                    rows = require_supabase().table("administrative_areas").select("id, district").execute().data or []
                    names: dict[str, str] = {str(r["id"]): str(r["district"]) for r in rows if r.get("id") is not None and r.get("district") is not None}
                    _name_cache["names"], _name_cache["failed_at"] = names, 0.0
                except Exception as e:  # noqa: BLE001 — names are display enrichment only
                    logger.warning(f"administrative area names unavailable: {e}")
                    _name_cache["failed_at"] = time.monotonic()
    return names.get(key) if names else None


def clear_area_cache() -> None:
    """Drop the cached administrative-area snapshot (and any failure back-off)."""
    with _area_lock:
        _area_cache["rows"], _area_cache["failed_at"] = (), 0.0
    with _name_lock:
        empty_names: dict[str, Any] = {}
        _name_cache["names"], _name_cache["failed_at"] = empty_names, 0.0


def _point_in_ring(lat: float, lng: float, ring: list[list[float]]) -> bool:
    """Ray-casting point-in-polygon for a single GeoJSON ring ([lng, lat] pairs)."""
    inside = False
    n = len(ring)
    j = n - 1
    for i in range(n):
        xi, yi = ring[i][0], ring[i][1]
        xj, yj = ring[j][0], ring[j][1]
        if ((yi > lat) != (yj > lat)) and (
            lng < (xj - xi) * (lat - yi) / ((yj - yi) or 1e-12) + xi
        ):
            inside = not inside
        j = i
    return inside


def _polygon_contains(lat: float, lng: float, rings: list[Any]) -> bool:
    """Outer ring contains the point and no hole does."""
    if not rings or not _point_in_ring(lat, lng, rings[0]):
        return False
    return not any(_point_in_ring(lat, lng, hole) for hole in rings[1:])


def _point_in_area(lat: float, lng: float, area: dict[str, Any]) -> bool:
    """True if (lat, lng) lies inside the area's GeoJSON Polygon/MultiPolygon."""
    bbox = area.get("bbox")
    if isinstance(bbox, list) and len(bbox) == 4:
        min_lng, min_lat, max_lng, max_lat = bbox
        if not (min_lat <= lat <= max_lat and min_lng <= lng <= max_lng):
            return False

    geom = area.get("geometry")
    if not isinstance(geom, dict):
        return False
    gtype = geom.get("type")
    coords = geom.get("coordinates") or []
    if gtype == "Polygon":
        return _polygon_contains(lat, lng, coords)
    if gtype == "MultiPolygon":
        return any(_polygon_contains(lat, lng, poly) for poly in coords)
    return False


def _ring_area_km2(ring: list[list[float]]) -> float:
    """Planar area of a lon/lat ring using a local equirectangular projection.

    Adequate for district-sized polygons near the equator (error well under 1 %
    for Malaysian districts). Returns an absolute value in km².
    """
    if len(ring) < 3:
        return 0.0
    mean_lat = sum(p[1] for p in ring) / len(ring)
    kx = 111.320 * cos(radians(mean_lat))
    ky = 110.574
    acc = 0.0
    for i in range(len(ring)):
        x1, y1 = ring[i][0] * kx, ring[i][1] * ky
        x2, y2 = ring[(i + 1) % len(ring)][0] * kx, ring[(i + 1) % len(ring)][1] * ky
        acc += x1 * y2 - x2 * y1
    return abs(acc) / 2.0


def _geometry_bbox(geom: dict[str, Any]) -> tuple[float, float, float, float] | None:
    """(min_lng, min_lat, max_lng, max_lat) of a GeoJSON Polygon/MultiPolygon."""
    coords = geom.get("coordinates") or []
    polys = [coords] if geom.get("type") == "Polygon" else coords if geom.get("type") == "MultiPolygon" else []
    pts = [p for poly in polys for p in (poly[0] if poly else [])]
    if not pts:
        return None
    return min(p[0] for p in pts), min(p[1] for p in pts), max(p[0] for p in pts), max(p[1] for p in pts)


def sample_points(area: dict[str, Any], n: int = 3, grid: int = 9) -> list[tuple[float, float]]:
    """Up to ``n`` (lat, lng) points spread across the district, deterministic.

    The centre comes first; each further point is the grid point inside the
    boundary that lies farthest from those already chosen. Without a boundary
    only the centre is returned. Used so a downpour or river away from the
    district centre is not missed by a single-point reading.
    """
    centre = (float(area["centroid_lat"]), float(area["centroid_lng"]))
    geom = area.get("geometry")
    box = area.get("bbox") if isinstance(area.get("bbox"), list) and len(area["bbox"]) == 4 else None
    if box is None and isinstance(geom, dict):
        box = _geometry_bbox(geom)
    if n <= 1 or not isinstance(geom, dict) or box is None:
        return [centre]
    min_lng, min_lat, max_lng, max_lat = (float(v) for v in box)
    inside = [
        (min_lat + (i + 0.5) * (max_lat - min_lat) / grid, min_lng + (j + 0.5) * (max_lng - min_lng) / grid)
        for i in range(grid) for j in range(grid)
    ]
    inside = [p for p in inside if _point_in_area(p[0], p[1], area)]
    if not inside:
        return [centre]
    # A concave district's centre can fall outside it; start from the nearest inside point then.
    first = centre if _point_in_area(*centre, area) else min(inside, key=lambda p: _haversine_km(*p, *centre))
    chosen = [first]
    pool = [p for p in inside if p != first]
    while len(chosen) < n and pool:
        far = max(pool, key=lambda p: min(_haversine_km(*p, *c) for c in chosen))
        if min(_haversine_km(*far, *c) for c in chosen) < 2.0:  # district too small for more distinct points
            break
        chosen.append(far)
        pool.remove(far)
    return [(round(lat, 4), round(lng, 4)) for lat, lng in chosen]


def area_km2(area: dict[str, Any]) -> float | None:
    """Land area (km²) of an administrative area from its boundary geometry.

    Returns None when no usable geometry is stored (never guesses).
    """
    geom = area.get("geometry")
    if not isinstance(geom, dict):
        return None
    polys: list[Any]
    if geom.get("type") == "Polygon":
        polys = [geom.get("coordinates") or []]
    elif geom.get("type") == "MultiPolygon":
        polys = list(geom.get("coordinates") or [])
    else:
        return None
    total = 0.0
    for rings in polys:
        if not rings:
            continue
        total += _ring_area_km2(rings[0])
        total -= sum(_ring_area_km2(h) for h in rings[1:])
    return total if total > 0 else None


def _norm_name(value: Any) -> str:
    text = " ".join(str(value or "").replace("_", " ").split()).lower()
    for prefix in ("wilayah persekutuan ", "w.p. ", "wp "):
        if text.startswith(prefix):
            text = text[len(prefix):]
    return text


def find_area(state: str | None, district: str | None) -> dict[str, Any] | None:
    """Canonical (state, district) lookup, case/space-insensitive. None if absent."""
    if not state or not district:
        return None
    s_key, d_key = _norm_name(state), _norm_name(district)
    for area in _cached_areas():
        if _norm_name(area.get("state")) == s_key and _norm_name(area.get("district")) == d_key:
            return dict(area)
    return None


def resolve_area_strict(
    lat: float, lng: float, max_nearest_km: float = 25.0
) -> tuple[dict[str, Any] | None, str]:
    """Resolve a point to an area and say HOW it was resolved.

    Returns ``(area, method)`` where method is ``"polygon"`` (point inside the
    district boundary), ``"nearest_centroid"`` (no boundary match but a
    district centroid lies within ``max_nearest_km``), or ``"unresolved"``.
    Unlike :func:`resolve_area_for_point` this never assigns a far-away
    district to a point (e.g. offshore or outside Malaysia).
    """
    areas = _cached_areas()
    if not areas:
        return None, "unavailable"
    for area in areas:
        if area.get("geometry") and _point_in_area(lat, lng, area):
            return dict(area), "polygon"
    nearest = nearest_area(lat, lng)
    if nearest is not None and float(nearest.get("distance_km") or 1e9) <= max_nearest_km:
        return nearest, "nearest_centroid"
    return None, "unresolved"


def resolve_area_for_point(lat: float, lng: float) -> dict[str, Any] | None:
    """Resolve (lat, lng) to its administrative area.

    Prefers an exact point-in-polygon match where geometry is available; falls
    back to the nearest centroid otherwise. Returns None only when no areas are
    loaded.
    """
    areas = _cached_areas()
    if not areas:
        return None

    for area in areas:
        if area.get("geometry") and _point_in_area(lat, lng, area):
            return dict(area)

    return nearest_area(lat, lng)


def nearest_area(lat: float, lng: float) -> dict[str, Any] | None:
    """Return the area whose centroid is nearest to (lat, lng), with distance_km."""
    areas = _cached_areas()
    best: dict[str, Any] | None = None
    best_km = float("inf")
    for area in areas:
        clat = area.get("centroid_lat")
        clng = area.get("centroid_lng")
        if clat is None or clng is None:
            continue
        dist = _haversine_km(lat, lng, float(clat), float(clng))
        if dist < best_km:
            best_km = dist
            best = dict(area)
            best["distance_km"] = dist
    return best


def population_for_point(lat: float, lng: float) -> int | None:
    """District population for the area containing/nearest to (lat, lng)."""
    area = resolve_area_for_point(lat, lng)
    if area is None:
        return None
    pop = area.get("population")
    return int(pop) if pop is not None else None


__all__ = [
    "area_km2",
    "find_area",
    "resolve_area_strict",
    "list_administrative_areas",
    "resolve_area_for_point",
    "nearest_area",
    "population_for_point",
    "clear_area_cache",
    "sample_points",
]
