"""Canonical location resolution for the incident location picker.

Source of truth for state/district is ``administrative_areas`` (DOSM +
PLANMalaysia). Nominatim (OpenStreetMap) is used only for what the canonical
table cannot provide: postcode ↔ coordinate lookups and a street label.

Zone
====
There is no separate "zone" dataset in this system. ``zone`` is defined as the
PLANMalaysia district code (``administrative_areas.district_code``, a.k.a.
*kod daerah*) of the resolved canonical district. It is returned as ``None``
when the district is unresolved — it is never inferred from a postcode.

Every response carries ``status`` (``resolved`` | ``partial`` | ``ambiguous`` |
``unresolved`` | ``unavailable``) and per-field sources so the UI can show an
unresolved-location indicator instead of silently substituting a default.
"""

from __future__ import annotations

import re
import threading
import time
from typing import Any

import httpx

from app.core.config import settings
from app.core.logger import logger
from app.services.geo import administrative_area_service as aas

_NOMINATIM = "https://nominatim.openstreetmap.org"
_TIMEOUT = 8.0
_MALAYSIA_BBOX = (0.8, 99.6, 7.5, 119.3)  # (min_lat, min_lng, max_lat, max_lng)
_CACHE: dict[str, tuple[float, Any]] = {}
_CACHE_TTL = 24 * 3600.0
_last_call = 0.0
_LOCK = threading.Lock()


def _ua() -> str:
    return f"{getattr(settings, 'PROJECT_NAME', 'Vanguard')} (NADMA EOC console; geocoding via backend)"


def _nominatim(path: str, params: dict[str, Any]) -> Any | None:
    """Cached, rate-limited (≤1 req/s per Nominatim policy) GET. None on failure."""
    global _last_call
    key = path + "?" + "&".join(f"{k}={params[k]}" for k in sorted(params))
    hit = _CACHE.get(key)
    if hit and time.time() - hit[0] < _CACHE_TTL:
        return hit[1]
    with _LOCK:
        wait = 1.0 - (time.time() - _last_call)
        if wait > 0:
            time.sleep(wait)
        _last_call = time.time()
    try:
        r = httpx.get(
            f"{_NOMINATIM}/{path}",
            params={**params, "format": "jsonv2"},
            headers={"User-Agent": _ua(), "Accept-Language": "en"},
            timeout=_TIMEOUT,
        )
        r.raise_for_status()
        data = r.json()
    except Exception as exc:  # noqa: BLE001
        logger.warning("Nominatim %s failed: %s", path, exc)
        return None
    _CACHE[key] = (time.time(), data)
    return data


def in_malaysia(lat: float, lng: float) -> bool:
    a, b, c, d = _MALAYSIA_BBOX
    return a <= lat <= c and b <= lng <= d


def _area_payload(area: dict[str, Any] | None) -> dict[str, Any]:
    if not area:
        return {"administrative_area_id": None, "state": None, "district": None, "zone": None}
    return {
        "administrative_area_id": str(area.get("id")) if area.get("id") else None,
        "state": area.get("state"),
        "district": area.get("district"),
        "zone": area.get("district_code"),
    }


def reverse(lat: float, lng: float) -> dict[str, Any]:
    """Pin → canonical state/district/zone (+ postcode/street from Nominatim)."""
    if not (-90 <= lat <= 90 and -180 <= lng <= 180) or not in_malaysia(lat, lng):
        return {"status": "unresolved", "lat": lat, "lng": lng, **_area_payload(None),
                "postcode": None, "street": None, "sources": {},
                "message": "The pin is outside Malaysia."}
    area, method = aas.resolve_area_strict(lat, lng)
    osm = _nominatim("reverse", {"lat": lat, "lon": lng, "zoom": 18, "addressdetails": 1})
    addr = (osm or {}).get("address") or {}
    display_name = (osm or {}).get("display_name")
    postcode = re.sub(r"\D", "", str(addr.get("postcode") or ""))[:5] or None
    street = addr.get("road") or addr.get("neighbourhood") or addr.get("suburb") or addr.get("village")
    # Town people actually use (Mentakab, Kuala Krai…); the console offers it as the
    # incident's district text while administrative_area_id keeps the canonical one.
    locality = (
        addr.get("town") or addr.get("city") or addr.get("village") or addr.get("suburb")
        or addr.get("municipality") or addr.get("hamlet")
    )
    if method == "unavailable":
        status = "unavailable"
    elif area is None:
        status = "unresolved"
    elif method == "polygon" and postcode:
        status = "resolved"
    else:
        status = "partial"
    return {
        "status": status,
        "lat": lat,
        "lng": lng,
        **_area_payload(area),
        "postcode": postcode if postcode and len(postcode) == 5 else None,
        "street": street,
        "locality": locality,
        "display_name": display_name,
        "sources": {
            "district": f"administrative_areas ({method})" if area else None,
            "postcode": "OpenStreetMap Nominatim" if postcode else None,
        },
        "message": None if status == "resolved" else (
            "Administrative data is unavailable." if status == "unavailable"
            else "No canonical district contains this point." if area is None
            else "District matched by nearest centroid (no boundary match)." if method == "nearest_centroid"
            else "Postcode could not be determined for this point."
        ),
    }


def forward(state: str | None, district: str | None, postcode: str | None) -> dict[str, Any]:
    """Selection → coordinate. District centroid (canonical) or postcode lookup."""
    pc = re.sub(r"\D", "", postcode or "")[:5] or None
    area = aas.find_area(state, district) if district else None

    if pc and len(pc) == 5:
        results = _nominatim(
            "search",
            {"postalcode": pc, "countrycodes": "my", "addressdetails": 1, "limit": 5},
        )
        hits = []
        for r in results or []:
            try:
                lat, lng = float(r["lat"]), float(r["lon"])
            except (KeyError, TypeError, ValueError):
                continue
            if not in_malaysia(lat, lng):
                continue
            hit_area, method = aas.resolve_area_strict(lat, lng)
            hits.append((lat, lng, hit_area, method))
        if hits:
            # Keep hits consistent with the officer's district selection if any.
            if area:
                matching = [h for h in hits if h[2] and str(h[2].get("id")) == str(area.get("id"))]
            else:
                matching = hits
            districts = {str(h[2].get("id")) for h in hits if h[2]}
            if matching:
                lat, lng, hit_area, method = matching[0]
                ambiguous = len(districts) > 1 and not area
                return {
                    "status": "ambiguous" if ambiguous else ("resolved" if hit_area else "partial"),
                    "lat": lat, "lng": lng, **_area_payload(hit_area), "postcode": pc,
                    "candidates": [
                        {**_area_payload(h[2]), "lat": h[0], "lng": h[1]} for h in hits if h[2]
                    ] if ambiguous else [],
                    "sources": {"coordinate": "OpenStreetMap Nominatim (postcode)", "district": f"administrative_areas ({method})"},
                    "message": "Postcode spans more than one district; confirm the district." if ambiguous else None,
                }
            return {
                "status": "ambiguous", "lat": None, "lng": None, **_area_payload(area), "postcode": pc,
                "candidates": [{**_area_payload(h[2]), "lat": h[0], "lng": h[1]} for h in hits if h[2]],
                "sources": {},
                "message": "Postcode does not lie in the selected district.",
            }
        if results is None and not area:
            return {"status": "unavailable", "lat": None, "lng": None, **_area_payload(None),
                    "postcode": pc, "candidates": [], "sources": {},
                    "message": "Postcode lookup service is unavailable."}

    if area and area.get("centroid_lat") is not None and area.get("centroid_lng") is not None:
        return {
            "status": "resolved" if not pc else "partial",
            "lat": float(area["centroid_lat"]), "lng": float(area["centroid_lng"]),
            **_area_payload(area), "postcode": None, "candidates": [],
            "sources": {"coordinate": "administrative_areas centroid"},
            "message": None if not pc else "Postcode not found; pin placed at district centre.",
        }
    return {
        "status": "unresolved", "lat": None, "lng": None, **_area_payload(area), "postcode": pc,
        "candidates": [], "sources": {},
        "message": "Location could not be resolved; adjust the pin manually.",
    }


__all__ = ["reverse", "forward", "in_malaysia"]
