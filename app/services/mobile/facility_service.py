"""Public emergency facilities near a citizen, from real-world place data.

Sourced from the places provider chain (Google Places → Geoapify → Overpass;
see ``agent/tools/gis/places.py``) instead of the officer-managed ``map_pois``
table: shelters / community halls, hospitals, clinics, pharmacies, police and
fire stations. Rows use the field names the mobile ``NearbyContact`` model
parses (``phone_number``, ``place``, ``distance_km`` …) plus ``source`` for
attribution.
"""

from typing import Any, Dict, List, Optional

from app.core.logger import logger

_RADIUS_KM = 10.0


def _row(p: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "id": p.get("id"),
        "name": p.get("name"),
        "category": p.get("category"),
        "kind": p.get("kind"),
        "phone_number": p.get("phone") or "",
        "place": p.get("address") or "",
        "lat": p.get("lat"),
        "lng": p.get("lng"),
        "distance_km": p.get("distance_km"),
        "opening_hours": p.get("opening_hours"),
        "website": None,
        "source": p.get("source"),
    }


def list_nearby_facilities(
    lat: Optional[float] = None,
    lng: Optional[float] = None,
    query: Optional[str] = None,
    limit: int = 20,
    radius_km: float = _RADIUS_KM,
) -> List[Dict[str, Any]]:
    """Nearest public emergency facilities, optionally filtered by name.

    With coordinates, places around that point are returned nearest first.
    With only ``query``, the text is geocoded (e.g. "Shah Alam") and places
    around that location are returned. Returns ``[]`` when no location can be
    resolved or no provider answers.
    """
    from agent.tools import gis

    needle = (query or "").strip().lower() or None
    if lat is None or lng is None:
        if not needle:
            return []
        hit = gis.geocode(query or "")
        if hit is None:
            logger.info("nearby facilities: could not geocode %r", query)
            return []
        lat, lng = hit.lat, hit.lng
        needle = None  # the query named the area, not a facility

    places = gis.get_places(float(lat), float(lng), radius_km, services=True)
    if needle:
        places = [p for p in places if needle in str(p.get("name", "")).lower()]
    return [_row(p) for p in places[: max(1, limit)]]
