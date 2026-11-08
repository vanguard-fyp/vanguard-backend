"""Real-world places for evacuation planning, from the most reliable source available.

``get_places(lat, lng, radius_km)`` returns evacuation centres / community
halls, hospitals, clinics and pharmacies near a point, nearest first, in the
POI-dict shape the evacuation nodes use (see ``osm_places``), plus a
``source`` key naming the provider (shown to the user as attribution).

Providers are tried in ``PLACES_PROVIDER_ORDER`` (default
``google,geoapify,overpass``); a provider with no API key is skipped:

* **google** — Google Places API (New) Nearby Search. Best coverage and
  labelling in Malaysia. Needs ``GOOGLE_PLACES_API_KEY`` (billing account;
  monthly free allowance). Only Pro-tier fields are requested (no phone /
  opening hours) to stay on the cheaper SKU. Google requires attribution when
  its data is shown, hence ``source = "Google"``.
* **geoapify** — Geoapify Places API (OpenStreetMap data on a hosted,
  rate-limited service). Needs ``GEOAPIFY_API_KEY`` (free plan, no card).
* **overpass** — public Overpass mirrors, then Nominatim (``osm_places``).
  No key, but slow and often overloaded.

A provider that errors or returns nothing moves on to the next one. Results
are cached for a few minutes per ~1 km cell. Never raises.
"""

from __future__ import annotations

from typing import Any

import httpx

from app.core.cache import ttl_cache
from app.core.logger import logger
from agent.config.settings import agent_settings
from agent.tools.gis.distance import calculate_distance
from agent.tools.gis import osm_places

_CACHE_SECONDS = 600
_TIMEOUT_S = 10.0

# ── Google Places API─────────────────────────────────────────────────────
_GOOGLE_URL = "https://places.googleapis.com/v1/places:searchNearby"
_GOOGLE_SEARCH_URL = "https://places.googleapis.com/v1/places:searchText"
_GOOGLE_SEARCH_FIELDS = (
    "places.id,places.displayName,places.location,places.formattedAddress,"
    "places.primaryType,places.primaryTypeDisplayName"
)
_MALAYSIA_RECT = {
    "low": {"latitude": 0.85, "longitude": 99.6},
    "high": {"latitude": 7.4, "longitude": 119.3},
}
_GOOGLE_FIELDS = (
    "places.id,places.displayName,places.location,places.primaryType,"
    "places.types,places.formattedAddress,places.businessStatus"
)
# One request per group (each returns at most 20, nearest first).
_GOOGLE_GROUPS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("Shelter", ("community_center", "city_hall")),
    ("Hospital", ("hospital", "general_hospital")),
    ("Clinic", ("medical_clinic", "medical_center", "doctor")),
    ("Pharmacy", ("pharmacy", "drugstore")),
)
_GOOGLE_SERVICE_GROUPS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("Police", ("police",)),
    ("Fire & Rescue", ("fire_station",)),
)


def _google(lat: float, lng: float, radius_m: int, services: bool = False) -> list[dict[str, Any]]:
    key = agent_settings.GOOGLE_PLACES_API_KEY
    headers = {"X-Goog-Api-Key": key, "X-Goog-FieldMask": _GOOGLE_FIELDS, "Content-Type": "application/json"}
    places: list[dict[str, Any]] = []
    with httpx.Client(timeout=_TIMEOUT_S) as client:
        for category, types in (*_GOOGLE_GROUPS, *(_GOOGLE_SERVICE_GROUPS if services else ())):
            body = {
                "includedPrimaryTypes": list(types),
                "maxResultCount": 20,
                # POPULARITY returns the prominent places in the radius
                "rankPreference": "POPULARITY",
                "regionCode": "MY",
                "locationRestriction": {
                    "circle": {"center": {"latitude": lat, "longitude": lng}, "radius": float(min(radius_m, 50000))}
                },
            }
            resp = client.post(_GOOGLE_URL, headers=headers, json=body)
            resp.raise_for_status()
            for p in resp.json().get("places") or []:
                if p.get("businessStatus") in ("CLOSED_PERMANENTLY", "CLOSED_TEMPORARILY"):
                    continue
                loc = p.get("location") or {}
                name = ((p.get("displayName") or {}).get("text") or "").strip()
                if not name or loc.get("latitude") is None:
                    continue
                types_set = set(p.get("types") or [])
                places.append(
                    {
                        "id": f"google-{p.get('id')}",
                        "name": name,
                        "category": category,
                        "kind": "Community hall" if category == "Shelter" else category,
                        "lat": float(loc["latitude"]),
                        "lng": float(loc["longitude"]),
                        "source": "Google",
                        "address": p.get("formattedAddress"),
                        "phone": None,
                        "opening_hours": None,
                        "emergency_department": category == "Hospital" and "general_hospital" in types_set,
                        "capacity_max": None,
                        "capacity_current": None,
                    }
                )
    return places


@ttl_cache(ttl_seconds=_CACHE_SECONDS)
def _google_search(query: str, limit: int) -> list[dict[str, Any]]:
    headers = {
        "X-Goog-Api-Key": agent_settings.GOOGLE_PLACES_API_KEY,
        "X-Goog-FieldMask": _GOOGLE_SEARCH_FIELDS,
        "Content-Type": "application/json",
    }
    body = {
        "textQuery": query,
        "pageSize": limit,
        "regionCode": "MY",
        "locationRestriction": {"rectangle": _MALAYSIA_RECT},
    }
    with httpx.Client(timeout=_TIMEOUT_S) as client:
        resp = client.post(_GOOGLE_SEARCH_URL, headers=headers, json=body)
        resp.raise_for_status()
    out: list[dict[str, Any]] = []
    for p in resp.json().get("places") or []:
        loc = p.get("location") or {}
        name = ((p.get("displayName") or {}).get("text") or "").strip()
        if not name or loc.get("latitude") is None:
            continue
        address = p.get("formattedAddress") or ""
        out.append(
            {
                "id": f"google-{p.get('id')}",
                "name": name,
                "address": address,
                "display_name": ", ".join(x for x in (name, address) if x),
                "type": p.get("primaryType"),
                "kind_label": (p.get("primaryTypeDisplayName") or {}).get("text"),
                "lat": float(loc["latitude"]),
                "lng": float(loc["longitude"]),
                "source": "Google",
            }
        )
    return out


def search_text(query: str, limit: int = 8) -> list[dict[str, Any]]:
    """Free-text place search in Malaysia through Google Places. Never raises;
    ``[]`` when no key is set or Google does not answer, so callers can fall back."""
    if not agent_settings.GOOGLE_PLACES_API_KEY:
        return []
    try:
        # Failures stay out of the cache, so the next search tries Google again.
        return _google_search(" ".join(query.lower().split()), max(1, min(limit, 20)))
    except Exception as exc:  # noqa: BLE001 — the caller has an OpenStreetMap fallback
        logger.warning("places: Google text search failed: %s", exc)
        return []


# ── Geoapify Places ─────────────────────────────────────────────────────────
_GEOAPIFY_URL = "https://api.geoapify.com/v2/places"
_GEOAPIFY_CATEGORIES = (
    "healthcare.hospital,healthcare.clinic_or_praxis,healthcare.pharmacy,"
    "activity.community_center,tourism.sights.city_hall"
)
_GEOAPIFY_SERVICE_CATEGORIES = "service.police,service.fire_station"


def _geoapify_category(cats: list[str]) -> str | None:
    joined = " ".join(cats)
    if "healthcare.hospital" in joined:
        return "Hospital"
    if "healthcare.pharmacy" in joined:
        return "Pharmacy"
    if "healthcare.clinic_or_praxis" in joined:
        return "Clinic"
    if "activity.community_center" in joined or "city_hall" in joined:
        return "Shelter"
    if "service.police" in joined:
        return "Police"
    if "service.fire_station" in joined:
        return "Fire & Rescue"
    return None


def _geoapify(lat: float, lng: float, radius_m: int, services: bool = False) -> list[dict[str, Any]]:
    params = {
        "categories": _GEOAPIFY_CATEGORIES + ("," + _GEOAPIFY_SERVICE_CATEGORIES if services else ""),
        "filter": f"circle:{lng},{lat},{radius_m}",
        "bias": f"proximity:{lng},{lat}",
        "limit": 300,
        "apiKey": agent_settings.GEOAPIFY_API_KEY,
    }
    resp = httpx.get(_GEOAPIFY_URL, params=params, timeout=_TIMEOUT_S)
    resp.raise_for_status()
    places: list[dict[str, Any]] = []
    for feat in resp.json().get("features") or []:
        prop = feat.get("properties") or {}
        cat = _geoapify_category(prop.get("categories") or [])
        name = str(prop.get("name") or "").strip()
        if cat is None or not name or prop.get("lat") is None:
            continue
        raw = (prop.get("datasource") or {}).get("raw") or {}
        places.append(
            {
                "id": f"geoapify-{prop.get('place_id')}",
                "name": name,
                "category": cat,
                "kind": "Community hall" if cat == "Shelter" else cat,
                "lat": float(prop["lat"]),
                "lng": float(prop["lon"]),
                "source": "Geoapify / OpenStreetMap",
                "address": prop.get("formatted"),
                "phone": raw.get("phone") or raw.get("contact:phone"),
                "opening_hours": raw.get("opening_hours"),
                "emergency_department": raw.get("emergency") == "yes",
                "capacity_max": None,
                "capacity_current": None,
            }
        )
    return places


# ── Overpass / Nominatim ───────────────────────────────────────────
def _overpass(lat: float, lng: float, radius_m: int, services: bool = False) -> list[dict[str, Any]]:
    places = osm_places.fetch_raw(lat, lng, radius_m, services)
    for p in places:
        p.setdefault("source", "OpenStreetMap")
        if p.get("source") == "osm":
            p["source"] = "OpenStreetMap"
    return places


_PROVIDERS = {
    "google": (_google, lambda: bool(agent_settings.GOOGLE_PLACES_API_KEY)),
    "geoapify": (_geoapify, lambda: bool(agent_settings.GEOAPIFY_API_KEY)),
    "overpass": (_overpass, lambda: True),
}


def _order() -> list[str]:
    raw = agent_settings.PLACES_PROVIDER_ORDER or "google,geoapify,overpass"
    return [p.strip().lower() for p in raw.split(",") if p.strip().lower() in _PROVIDERS]


@ttl_cache(ttl_seconds=_CACHE_SECONDS)
def _cached(lat: float, lng: float, radius_m: int, services: bool = False) -> list[dict[str, Any]]:
    for name in _order():
        fetch, enabled = _PROVIDERS[name]
        if not enabled():
            continue
        try:
            places = fetch(lat, lng, radius_m, services)
        except Exception as exc:  # noqa: BLE001 — try the next provider
            logger.warning("places: %s failed: %s", name, exc)
            continue
        if places:
            return places
        logger.info("places: %s returned nothing; trying the next provider.", name)
    return []


def get_places(lat: float, lng: float, radius_km: float, services: bool = False) -> list[dict[str, Any]]:
    """Named refuges / medical places within ``radius_km`` of a point, nearest first.

    ``services=True`` adds police and fire stations (for the map's facilities
    layer; the evacuation planner never routes to them).
    """
    try:
        radius_m = int(max(500, min(radius_km, 30) * 1000))
        places = _cached(round(lat, 2), round(lng, 2), radius_m, services)
    except Exception as exc:  # noqa: BLE001 — never raise into graph nodes
        logger.warning("places: lookup failed: %s", exc)
        return []
    out: list[dict[str, Any]] = []
    seen: set[tuple[str, int, int]] = set()
    for p in places:
        dist = calculate_distance(lat, lng, p["lat"], p["lng"])
        if dist > radius_km:
            continue  # the cache cell is ~1 km wide; re-check from the exact origin
        key = (p["name"].lower(), round(p["lat"] * 1000), round(p["lng"] * 1000))
        if key in seen:
            continue
        seen.add(key)
        out.append({**p, "distance_km": round(dist, 3)})
    out.sort(key=lambda p: p["distance_km"])
    return out


__all__ = ["get_places", "search_text"]
