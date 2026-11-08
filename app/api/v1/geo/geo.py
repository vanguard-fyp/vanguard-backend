"""Location resolution and external GIS layers (backend-proxied)."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query

from app.core.security import get_current_user
from app.services.geo import geocode_service, gis_layer_service

router = APIRouter(prefix="/geo", tags=["Geo & GIS"])


@router.get("/reverse", response_model=Dict[str, Any])
def reverse_geocode(
    lat: float = Query(..., ge=-90, le=90),
    lng: float = Query(..., ge=-180, le=180),
    current_user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    """Pin → canonical state/district/zone (administrative_areas) + postcode (OSM)."""
    return geocode_service.reverse(lat, lng)


@router.get("/forward", response_model=Dict[str, Any])
def forward_geocode(
    state: Optional[str] = Query(None, max_length=60),
    district: Optional[str] = Query(None, max_length=60),
    postcode: Optional[str] = Query(None, max_length=10),
    current_user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    """Selection → coordinate (district centroid or postcode lookup) with ambiguity info."""
    if not (district or postcode):
        raise HTTPException(status_code=422, detail="Provide a district or a postcode.")
    return geocode_service.forward(state, district, postcode)


@router.get("/search", response_model=List[Dict[str, Any]])
def search_places(
    q: str = Query(..., min_length=1, max_length=100),
    limit: int = Query(6, ge=1, le=10),
    google: bool = Query(False, description="Also search Google Places (billed), for the GIS map search"),
    current_user: Dict[str, Any] = Depends(get_current_user),
) -> List[Dict[str, Any]]:
    """Real places and addresses in Malaysia, for map and form search."""
    return geocode_service.search_places(q, limit, use_google=google)


@router.get("/layers", response_model=List[Dict[str, Any]])
def list_gis_layers(current_user: Dict[str, Any] = Depends(get_current_user)) -> List[Dict[str, Any]]:
    """Verified PlanMalaysia layers available to the map, with coverage notes."""
    return gis_layer_service.list_layers()


@router.get("/layers/{layer_key}", response_model=Dict[str, Any])
def get_gis_layer(layer_key: str, current_user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
    """Validated features for one layer; ``status`` is ok | degraded | unavailable."""
    result = gis_layer_service.get_layer(layer_key)
    if result.get("status") == "unknown_layer":
        raise HTTPException(status_code=404, detail=f"Unknown layer '{layer_key}'")
    return result
