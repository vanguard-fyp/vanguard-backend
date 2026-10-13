"""Public emergency facility lookup (Hospital / Shelter) from map_pois."""

from typing import Any, Dict, List, Optional

from fastapi import HTTPException

from app.services.base import require_supabase
from app.core.logger import logger


def list_nearby_facilities(
    lat: Optional[float] = None,
    lng: Optional[float] = None,
    query: Optional[str] = None,
    limit: int = 20,
) -> List[Dict[str, Any]]:
    """Return public emergency facilities (Hospital / Shelter) from map_pois,
    optionally ranked by proximity to the citizen or filtered by a text query.
    """
    supabase = require_supabase()
    try:
        q = supabase.table("map_pois").select("*").in_("category", ["Hospital", "Shelter"])
        res = q.execute()
    except Exception as e:
        logger.error(f"Nearby facilities error: {e}")
        raise HTTPException(status_code=500, detail=str(e))

    rows = [r for r in (res.data or []) if isinstance(r, dict)]

    if query:
        ql = query.lower()
        rows = [r for r in rows if ql in str(r.get("name", "")).lower() or ql in str(r.get("details", "")).lower()]

    from math import radians, sin, cos, asin, sqrt

    def _dist_km(r: Dict[str, Any]) -> float:
        if lat is None or lng is None or r.get("lat") is None or r.get("lng") is None:
            return float("inf")
        earth = 6371.0
        d_lat = radians(float(r["lat"]) - lat)
        d_lng = radians(float(r["lng"]) - lng)
        a = sin(d_lat / 2) ** 2 + cos(radians(lat)) * cos(radians(float(r["lat"]))) * sin(d_lng / 2) ** 2
        return 2 * earth * asin(sqrt(a))

    if lat is not None and lng is not None:
        for r in rows:
            r["distance_km"] = round(_dist_km(r), 2)
        rows.sort(key=lambda r: r.get("distance_km", float("inf")))

    return rows[: max(1, limit)]
