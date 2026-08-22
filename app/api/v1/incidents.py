from typing import List, Optional
from fastapi import APIRouter, Query, status

from app.models.incident import (
    IncidentCreate,
    IncidentResponse,
    IncidentUpdate,
    MapPOICreate,
    MapPOIResponse,
    MapPOIUpdate,
)
from app.services import incident_service

router = APIRouter(prefix="/incidents", tags=["Incidents & Situational Intelligence"])


# ─── Incidents ────────────────────────────────────────────────────────────────

@router.get("", response_model=List[IncidentResponse])
def list_incidents(
    severity: Optional[str] = Query(None, description="Filter by severity (Critical, High, Medium, Low)"),
    status: Optional[str] = Query(None, alias="status", description="Filter by status (Unverified, Verified, Responding, Resolved)"),
    district: Optional[str] = Query(None, description="Filter by district name"),
) -> List[IncidentResponse]:
    """Retrieve all disaster incident reports with optional query filters."""
    incidents = incident_service.list_incidents(severity=severity, status_filter=status, district=district)
    return [IncidentResponse.model_validate(item) for item in incidents]


@router.get("/{incident_id}", response_model=IncidentResponse)
def get_incident(incident_id: str) -> IncidentResponse:
    """Retrieve single incident details by ID."""
    incident = incident_service.get_incident_by_id(incident_id)
    return IncidentResponse.model_validate(incident)


@router.post("", response_model=IncidentResponse, status_code=status.HTTP_201_CREATED)
def create_incident(payload: IncidentCreate) -> IncidentResponse:
    """Create a new disaster incident report (from citizen report or sensor telemetry)."""
    created = incident_service.create_incident(payload)
    return IncidentResponse.model_validate(created)


@router.patch("/{incident_id}", response_model=IncidentResponse)
def update_incident(incident_id: str, payload: IncidentUpdate) -> IncidentResponse:
    """Update details, severity, or verification status of an incident."""
    updated = incident_service.update_incident(incident_id, payload)
    return IncidentResponse.model_validate(updated)


@router.delete("/{incident_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_incident(incident_id: str) -> None:
    """Delete an incident report."""
    incident_service.delete_incident(incident_id)
    return None


# ─── Points of Interest (POIs) ────────────────────────────────────────────────

@router.get("/pois", response_model=List[MapPOIResponse])
def list_map_pois() -> List[MapPOIResponse]:
    """Retrieve GIS Map Points of Interest (Shelters, Hospitals, Schools, Utilities, Road Closures)."""
    pois = incident_service.list_map_pois()
    return [MapPOIResponse.model_validate(poi) for poi in pois]


@router.post("/pois", response_model=MapPOIResponse, status_code=status.HTTP_201_CREATED)
def create_map_poi(payload: MapPOICreate) -> MapPOIResponse:
    """Register a new Map Point of Interest (Shelter, Hospital, Utility, etc.)."""
    created = incident_service.create_map_poi(payload)
    return MapPOIResponse.model_validate(created)


@router.patch("/pois/{poi_id}", response_model=MapPOIResponse)
def update_map_poi(poi_id: str, payload: MapPOIUpdate) -> MapPOIResponse:
    """Update details, status, or capacity of a Map Point of Interest."""
    updated = incident_service.update_map_poi(poi_id, payload)
    return MapPOIResponse.model_validate(updated)


@router.delete("/pois/{poi_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_map_poi(poi_id: str) -> None:
    """Delete a Map Point of Interest."""
    incident_service.delete_map_poi(poi_id)
    return None
