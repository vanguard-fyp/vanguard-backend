"""Public emergency facility directory for the mobile app.

Personal (per-citizen) emergency contacts live in Supabase (owner-scoped) and
are accessed directly by the app. This router only serves the PUBLIC facility
directory (`/emergency-contacts/nearby`), sourced from real-world place data
(Google Places → Geoapify → Overpass) — shelters, hospitals, clinics,
pharmacies, police and fire stations.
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
    limit: int = Query(20, ge=1, le=300),
    radius_km: float = Query(10.0, ge=1, le=30, description="Search radius around the citizen"),
) -> List[Dict[str, Any]]:
    """Nearest public emergency facilities from real-world place data."""
    return mobile_service.list_nearby_facilities(lat=lat, lng=lng, query=q, limit=limit, radius_km=radius_km)
