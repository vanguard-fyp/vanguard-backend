"""Public emergency facility directory for the mobile app.

Personal (per-citizen) emergency contacts live in Supabase (owner-scoped) and
are accessed directly by the app. This router only serves the PUBLIC facility
directory (`/emergency-contacts/nearby`), sourced from `map_pois`
(Hospital / Shelter), which is shared operational data owned by the backend.
"""

from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Query

from app.services import mobile_service

router = APIRouter(prefix="/emergency-contacts", tags=["Emergency Facilities"])


@router.get("/nearby", response_model=List[Dict[str, Any]])
def list_nearby_facilities(
    lat: Optional[float] = Query(None, description="Citizen latitude (orders results by distance)"),
    lng: Optional[float] = Query(None, description="Citizen longitude"),
    q: Optional[str] = Query(None, description="Text search over facility name/details"),
    limit: int = Query(20, ge=1, le=100),
) -> List[Dict[str, Any]]:
    """Nearest public emergency facilities (hospitals / shelters) from map POIs."""
    return mobile_service.list_nearby_facilities(lat=lat, lng=lng, query=q, limit=limit)
