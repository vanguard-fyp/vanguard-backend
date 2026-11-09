"""
Nearby facilities proxy endpoint — uses Nominatim (OSM's geocoding API).

Nominatim is accessible from this network (unlike Overpass which is firewall-blocked).
It returns real OSM place data for hospitals, clinics, police stations, fire stations,
shelters, schools, and pharmacies within a bounding box around the queried coordinate.

Rate-limit: Nominatim allows 1 req/sec; we batch all amenity types into sequential calls
but return results incrementally to the frontend via a single combined response.
"""

from typing import cast

import asyncio
import math
from typing import Any

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import JSONResponse

from app.core.security import get_authenticated_user

router = APIRouter(prefix="/overpass", tags=["overpass"])

NOMINATIM_BASE = "https://nominatim.openstreetmap.org/search"
USER_AGENT = "VanguardDisasterManagement/1.0 (academic; fyp)"

# Amenity types to fetch grouped into batches (Nominatim: 1 query per amenity type)
AMENITY_GROUPS: list[dict[str, Any]] = [
    {"key": "amenity", "value": "hospital",     "category": "Hospital"},
    {"key": "amenity", "value": "clinic",        "category": "Clinic"},
    {"key": "amenity", "value": "doctors",       "category": "Clinic"},
    {"key": "amenity", "value": "police",        "category": "Police Station"},
    {"key": "amenity", "value": "fire_station",  "category": "Fire Station"},
    {"key": "amenity", "value": "school",        "category": "School"},
    {"key": "amenity", "value": "shelter",       "category": "Shelter"},
    {"key": "amenity", "value": "community_centre", "category": "Shelter"},
    {"key": "amenity", "value": "pharmacy",      "category": "Pharmacy"},
]


def _bounding_box(lat: float, lon: float, radius_m: int) -> tuple[float, float, float, float]:
    """Compute (min_lon, min_lat, max_lon, max_lat) for a circular bbox."""
    # 1 degree lat ≈ 111 km
    delta_lat = radius_m / 111_000
    delta_lon = radius_m / (111_000 * math.cos(math.radians(lat)))
    return (lon - delta_lon, lat - delta_lat, lon + delta_lon, lat + delta_lat)


# def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
#     r = 6371.0
#     to_rad = lambda d: d * math.pi / 180
#     dlat = to_rad(lat2 - lat1)
#     dlon = to_rad(lon2 - lon1)
#     return r * 2 * math.asin(math.sqrt(a))

def _haversine_km(
    lat1: float,
    lon1: float,
    lat2: float,
    lon2: float,
) -> float:
    r = 6371.0

    dlat = math.radians(lat2 - lat1)
    dlon = math.radians(lon2 - lon1)

    a = (
        math.sin(dlat / 2) ** 2
        + math.cos(math.radians(lat1))
        * math.cos(math.radians(lat2))
        * math.sin(dlon / 2) ** 2
    )

    return r * 2 * math.asin(math.sqrt(a))


async def _fetch_amenity(
    client: httpx.AsyncClient,
    amenity_value: str,
    viewbox: str,
    limit: int,
) -> list[dict[str, Any]]:
    """Fetch one amenity type from Nominatim. Returns raw result list."""
    params = {
        "amenity": amenity_value,
        "format": "json",
        "limit": min(limit, 50),
        "viewbox": viewbox,
        "bounded": "1",
        "addressdetails": "1",
        "extratags": "1",
    }
    try:
        resp = await client.get(NOMINATIM_BASE, params=params)
        if resp.status_code == 200:
            return cast(list[dict[str, Any]], resp.json())
    except Exception:
        pass
    return []


@router.post("/query")
async def proxy_overpass(
    lat: float = Query(..., description="Centre latitude"),
    lng: float = Query(..., description="Centre longitude"),
    radius: int = Query(8000, ge=500, le=30000, description="Search radius in metres"),
    limit: int = Query(60, ge=1, le=200, description="Max result elements per amenity type"),
    current_user: dict[str, Any] = Depends(get_authenticated_user),
) -> JSONResponse:
    """
    Fetch nearby emergency facilities via Nominatim (OSM geocoding API).
    Returns data in Overpass-compatible JSON format so the frontend parser is unchanged.
    """
    bbox = _bounding_box(lat, lng, radius)
    viewbox = f"{bbox[0]},{bbox[1]},{bbox[2]},{bbox[3]}"

    # per-amenity limit — spread the total across amenity types
    per_type_limit = max(5, limit // len(AMENITY_GROUPS))

    elements: list[dict[str, Any]] = []
    seen_ids: set[str] = set()

    headers = {
        "User-Agent": USER_AGENT,
        "Accept": "application/json",
        "Accept-Language": "en",
    }

    async with httpx.AsyncClient(headers=headers, timeout=15.0) as client:
        for group in AMENITY_GROUPS:
            results = await _fetch_amenity(client, group["value"], viewbox, per_type_limit)

            for place in results:
                osm_id = f"{place.get('osm_type','node')}-{place.get('osm_id','0')}"
                if osm_id in seen_ids:
                    continue
                seen_ids.add(osm_id)

                try:
                    p_lat = float(place["lat"])
                    p_lon = float(place["lon"])
                except (KeyError, ValueError):
                    continue

                dist_km = _haversine_km(lat, lng, p_lat, p_lon)
                if dist_km > radius / 1000:
                    continue

                addr = place.get("address") or {}
                extratags = place.get("extratags") or {}

                # Build tags dict compatible with the frontend's Overpass parser
                tags: dict[str, str] = {
                    "amenity": group["value"],
                    "name": place.get("display_name", "").split(",")[0].strip(),
                    "addr:city": addr.get("city") or addr.get("town") or addr.get("county") or "",
                    "addr:state": addr.get("state") or "",
                    "addr:suburb": addr.get("suburb") or addr.get("neighbourhood") or "",
                }
                if extratags.get("phone"):
                    tags["phone"] = extratags["phone"]
                if extratags.get("opening_hours"):
                    tags["opening_hours"] = extratags["opening_hours"]
                if extratags.get("website"):
                    tags["website"] = extratags["website"]

                elements.append({
                    "type": place.get("osm_type", "node"),
                    "id": place.get("osm_id", 0),
                    "lat": p_lat,
                    "lon": p_lon,
                    "tags": tags,
                    # Extra metadata for frontend convenience
                    "_category": group["category"],
                    "_dist_km": round(dist_km, 2),
                })

            # Nominatim rate-limit: 1 request per second
            await asyncio.sleep(1.05)

    # Sort by distance
    elements.sort(key=lambda e: float(e.get("_dist_km", 9999)))

    return JSONResponse(content={"version": 0.6, "elements": elements})
