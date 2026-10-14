"""Real-world evacuation destinations from OpenStreetMap (agent-only integration).

``fetch_raw`` returns named evacuation centres / community halls, hospitals, clinics and
pharmacies around a point, nearest first, in the same POI-dict shape the
evacuation nodes already use::

    {"id": "osm-node-123", "name": ..., "category": "Shelter" | "Hospital" |
     "Clinic" | "Pharmacy", "lat": ..., "lng": ..., "distance_km": ...,
     "source": "osm", "address": ..., "phone": ..., "opening_hours": ...,
     "capacity_max": int | None, "capacity_current": None}

Data source: the Overpass API (several public mirrors, tried in order), with
Nominatim as a last resort when every Overpass mirror is down or blocked. The
tag mapping mirrors the mobile app's ``OverpassNearbyService`` so the planner
picks from the same places the citizen sees on the map.

``amenity=shelter`` is not used at all: in Malaysian OSM data it is mostly bus
stops, gazebos and picnic huts. Refuges are community halls / town halls and
places tagged ``emergency=evacuation_centre`` (or similar).

Used as the keyless fallback of ``agent.tools.gis.places.get_places`` (which
caches results and adds distances).
"""

from __future__ import annotations

import math
from typing import Any

import httpx

from app.core.logger import logger

# Keyless fallback only (see agent/tools/gis/places.py for the provider chain).
# Short timeouts: a busy public mirror is better skipped than waited on.
_OVERPASS_ENDPOINTS = (
    "https://overpass-api.de/api/interpreter",
    "https://lz4.overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
)
_NOMINATIM = "https://nominatim.openstreetmap.org/search"
_HEADERS = {"User-Agent": "VanguardDisasterManagement/1.0 (academic; fyp)", "Accept": "application/json"}
_TIMEOUT_S = 10.0

# amenity=shelter is deliberately absent: in Malaysian OSM data it is almost
# always a bus stop, gazebo or picnic hut, even without a shelter_type tag.
_AMENITY = {
    "community_centre": "Shelter",
    "public_hall": "Shelter",
    "townhall": "Shelter",
    "hospital": "Hospital",
    "clinic": "Clinic",
    "doctors": "Clinic",
    "health_post": "Clinic",
    "pharmacy": "Pharmacy",
}
_HEALTHCARE = {"hospital": "Hospital", "clinic": "Clinic", "health_post": "Clinic", "pharmacy": "Pharmacy"}
_EMERGENCY = {"evacuation_centre": "Shelter", "shelter": "Shelter", "disaster_shelter": "Shelter"}
# Emergency services: shown on the map's facilities layer, never evacuation targets.
_SERVICES = {"police": "Police", "fire_station": "Fire & Rescue"}

def _category(tags: dict[str, Any], services: bool = False) -> str | None:
    # social_facility=shelter (homeless / women's / child-protection shelters)
    # is deliberately excluded: those are not public evacuation refuges.
    emergency = str(tags.get("emergency") or "")
    if emergency in _EMERGENCY:
        return _EMERGENCY[emergency]
    amenity = str(tags.get("amenity") or "")
    if amenity in _AMENITY:
        return _AMENITY[amenity]
    if services and amenity in _SERVICES:
        return _SERVICES[amenity]
    healthcare = str(tags.get("healthcare") or "")
    return _HEALTHCARE.get(healthcare)


def _kind(tags: dict[str, Any], category: str) -> str:
    """Plain-language place type shown to the citizen."""
    if category != "Shelter":
        return category
    if str(tags.get("emergency") or "") in _EMERGENCY:
        return "Evacuation centre"
    if str(tags.get("amenity") or "") in ("community_centre", "public_hall", "townhall"):
        return "Community hall"
    return "Shelter"


def _address(tags: dict[str, Any]) -> str | None:
    parts = [tags.get("addr:housenumber"), tags.get("addr:street"), tags.get("addr:city") or tags.get("addr:suburb")]
    text = ", ".join(str(p) for p in parts if p)
    return text or tags.get("addr:full")


def _int(value: Any) -> int | None:
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return None


def _overpass_query(lat: float, lng: float, radius_m: int, services: bool = False) -> str:
    amen = "|".join([*_AMENITY, *(_SERVICES if services else ())])
    hc = "|".join(_HEALTHCARE)
    em = "|".join(_EMERGENCY)
    around = f"(around:{radius_m},{lat},{lng})"
    selectors = [
        f'nwr["amenity"~"^({amen})$"]{around};',
        f'nwr["healthcare"~"^({hc})$"]{around};',
        f'nwr["emergency"~"^({em})$"]{around};',
    ]
    return f"[out:json][timeout:{int(_TIMEOUT_S)}];(" + "".join(selectors) + ");out center tags 1500;"


def _from_overpass(lat: float, lng: float, radius_m: int, services: bool = False) -> list[dict[str, Any]] | None:
    query = _overpass_query(lat, lng, radius_m, services)
    for url in _OVERPASS_ENDPOINTS:
        try:
            resp = httpx.post(url, data={"data": query}, headers=_HEADERS, timeout=_TIMEOUT_S)
            resp.raise_for_status()
            elements = resp.json().get("elements") or []
        except (httpx.HTTPError, ValueError) as exc:
            logger.warning("osm_places: Overpass %s failed: %s", url, exc)
            continue
        places: list[dict[str, Any]] = []
        for el in elements:
            tags = el.get("tags") or {}
            cat = _category(tags, services)
            name = str(tags.get("name") or tags.get("name:en") or tags.get("name:ms") or "").strip()
            if cat is None or not name:
                continue  # unnamed places cannot be navigated to by name
            plat = el.get("lat", (el.get("center") or {}).get("lat"))
            plng = el.get("lon", (el.get("center") or {}).get("lon"))
            if plat is None or plng is None:
                continue
            places.append(
                {
                    "id": f"osm-{el.get('type', 'node')}-{el.get('id')}",
                    "name": name,
                    "category": cat,
                    "kind": _kind(tags, cat),
                    "lat": float(plat),
                    "lng": float(plng),
                    "source": "osm",
                    "address": _address(tags),
                    "phone": tags.get("phone") or tags.get("contact:phone"),
                    "opening_hours": tags.get("opening_hours"),
                    "emergency_department": tags.get("emergency") == "yes",
                    "capacity_max": _int(tags.get("capacity")),
                    "capacity_current": None,
                }
            )
        return places
    return None


def _from_nominatim(lat: float, lng: float, radius_m: int, services: bool = False) -> list[dict[str, Any]]:
    d_lat = radius_m / 111_000
    d_lng = radius_m / (111_000 * max(0.1, math.cos(math.radians(lat))))
    viewbox = f"{lng - d_lng},{lat + d_lat},{lng + d_lng},{lat - d_lat}"
    places: list[dict[str, Any]] = []
    with httpx.Client(headers=_HEADERS, timeout=15.0) as client:
        kinds = [("community_centre", "Shelter"), ("hospital", "Hospital"), ("clinic", "Clinic"), ("pharmacy", "Pharmacy")]
        if services:
            kinds += [("police", "Police"), ("fire_station", "Fire & Rescue")]
        for amenity, cat in kinds:
            try:
                rows = client.get(
                    _NOMINATIM,
                    params={"amenity": amenity, "format": "json", "limit": 20, "viewbox": viewbox, "bounded": 1},
                ).json()
            except (httpx.HTTPError, ValueError) as exc:
                logger.warning("osm_places: Nominatim %s failed: %s", amenity, exc)
                continue
            for r in rows or []:
                name = str(r.get("name") or str(r.get("display_name") or "").split(",")[0]).strip()
                if not name:
                    continue
                places.append(
                    {
                        "id": f"osm-{r.get('osm_type', 'node')}-{r.get('osm_id')}",
                        "name": name,
                        "category": cat,
                        "kind": "Community hall" if cat == "Shelter" else cat,
                        "lat": float(r["lat"]),
                        "lng": float(r["lon"]),
                        "source": "osm",
                        "address": r.get("display_name"),
                        "phone": None,
                        "opening_hours": None,
                        "emergency_department": False,
                        "capacity_max": None,
                        "capacity_current": None,
                    }
                )
    return places


def fetch_raw(lat: float, lng: float, radius_m: int, services: bool = False) -> list[dict[str, Any]]:
    """Overpass first, Nominatim when every mirror fails (uncached; see ``places``).

    ``services=True`` also returns police and fire stations (map layer only).
    """
    places = _from_overpass(lat, lng, radius_m, services)
    if places is None:
        logger.warning("osm_places: every Overpass mirror failed; using Nominatim.")
        places = _from_nominatim(lat, lng, radius_m, services)
    return places


__all__ = ["fetch_raw"]
