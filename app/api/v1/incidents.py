from fastapi.responses import StreamingResponse
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.models.incident import (
    AssistanceRequestCreate,
    AssistanceRequestResponse,
    EvacuationRouteResponse,
    IncidentCreate,
    IncidentResponse,
    IncidentUpdate,
    MapPOICreate,
    MapPOIResponse,
    MapPOIUpdate,
)
from app.services import incident_service, mobile_service
from app.core.security import get_current_user, require_roles, require_permission

router = APIRouter(prefix="/incidents", tags=["Incidents & Situational Intelligence"])


# ─── Live Global GDACS Disasters Feed ─────────────────────────────────────────

@router.get("/global", response_model=List[Dict[str, Any]])
def list_global_disasters(
    refresh: bool = Query(False, description="Force refresh from external GDACS RSS feed")
) -> List[Dict[str, Any]]:
    """Retrieve live global disaster telemetry from GDACS (Earthquakes, Cyclones, Floods, Volcanoes)."""
    from app.services import gdacs_service
    return gdacs_service.get_live_global_disasters(force_refresh=refresh)


# ─── Cities Search Index ──────────────────────────────────────────────────────

@router.get("/cities", response_model=List[Dict[str, Any]])
def list_cities() -> List[Dict[str, Any]]:
    """Return deduplicated geographic search index from incidents + POIs for the map search bar."""
    return incident_service.list_cities()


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


# ─── AI-Recommended Evacuation Routes ─────────────────────────────────────────
# NOTE: registered before the dynamic `/{incident_id}` route so the literal
# path segment is not captured as an incident id.

@router.get("/evacuation-routes", response_model=List[EvacuationRouteResponse])
def list_evacuation_routes(
    lat: Optional[float] = Query(None, description="Origin latitude (orders routes by proximity)"),
    lng: Optional[float] = Query(None, description="Origin longitude (orders routes by proximity)"),
) -> List[EvacuationRouteResponse]:
    """Retrieve active AI-recommended evacuation routes for the disaster map."""
    routes = mobile_service.list_evacuation_routes(lat=lat, lng=lng)
    return [EvacuationRouteResponse.model_validate(r) for r in routes]


# ─── Disaster-Affected Areas (Polygons & Perimeters) ──────────────────────────
# NOTE: must be registered before /{incident_id} to prevent path collision.

@router.get("/affected-areas", response_model=List[Dict[str, Any]])
def list_affected_areas() -> List[Dict[str, Any]]:
    """Return active disaster impact perimeters and hazard zones for the map overlay.

    Checks the dedicated affected_areas table first, then synthesises dynamic
    perimeters from live incidents with known coordinates as a fallback.
    """
    return mobile_service.list_affected_areas()


# ─── Citizen Emergency Assistance Requests (Rescue / Medical) ─────────────────

@router.get("/assistance-requests", response_model=List[AssistanceRequestResponse])
def list_assistance_requests(
    status: Optional[str] = Query(None, alias="status", description="Filter by status"),
    reporter_contact: Optional[str] = Query(None, description="Filter by reporter contact"),
) -> List[AssistanceRequestResponse]:
    """List citizen emergency assistance (Rescue / Medical) requests."""
    rows = mobile_service.list_assistance_requests(status_filter=status, reporter_contact=reporter_contact)
    return [AssistanceRequestResponse.model_validate(r) for r in rows]


@router.post("/assistance-requests", response_model=AssistanceRequestResponse, status_code=status.HTTP_201_CREATED)
def create_assistance_request(
    payload: AssistanceRequestCreate,
    current_user: Dict[str, Any] = Depends(get_current_user),
) -> AssistanceRequestResponse:
    """Submit a citizen emergency Rescue or Medical assistance request."""
    created = mobile_service.create_assistance_request(payload, current_user=current_user)
    return AssistanceRequestResponse.model_validate(created)


@router.patch("/assistance-requests/{request_id}/status", response_model=AssistanceRequestResponse)
def update_assistance_request_status(
    request_id: str,
    payload: Dict[str, Any],
) -> AssistanceRequestResponse:
    """Update an assistance request's status (web Rescue Operations close-loop)."""
    new_status = payload.get("status")
    if not new_status:
        raise HTTPException(status_code=422, detail="status is required")
    updated = mobile_service.update_assistance_status(
        request_id,
        new_status,
        linked_incident_id=payload.get("linked_incident_id") or payload.get("linkedIncidentId"),
    )
    return AssistanceRequestResponse.model_validate(updated)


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


@router.post("", response_model=IncidentResponse, status_code=status.HTTP_201_CREATED)
def create_incident(
    payload: IncidentCreate,
    current_user: Dict[str, Any] = Depends(get_current_user),
) -> IncidentResponse:
    """Create a new disaster incident report (from citizen report, agency patrol, or sensor telemetry)."""
    created = incident_service.create_incident(payload, current_user=current_user)
    return IncidentResponse.model_validate(created)


@router.get("/{incident_id}", response_model=IncidentResponse)
def get_incident(incident_id: str) -> IncidentResponse:
    """Retrieve single incident details by ID."""
    incident = incident_service.get_incident_by_id(incident_id)
    return IncidentResponse.model_validate(incident)


def _incident_public_id(incident_id: str) -> str:
    """Resolve an incident's public-facing id (e.g. INC-2026-001) for use in filenames."""
    try:
        incident = incident_service.get_incident_by_id(incident_id)
        return incident.get("displayId") or incident.get("display_id") or incident_id
    except Exception:
        return incident_id


@router.get("/{incident_id}/logs", response_model=List[Dict[str, Any]])
def get_incident_logs(incident_id: str) -> List[Dict[str, Any]]:
    """Retrieve the full operational audit log for a specific incident."""
    return incident_service.get_incident_logs(incident_id)


@router.get("/{incident_id}/sitrep-pdf")
def export_incident_sitrep_pdf(incident_id: str) -> StreamingResponse:
    """Generate and download official Malaysian NADMA Situational Report (SITREP) PDF."""
    from fastapi.responses import StreamingResponse
    from app.services.export_service import generate_sitrep_pdf
    buf = generate_sitrep_pdf(incident_id)
    public_id = _incident_public_id(incident_id)
    return StreamingResponse(
        buf,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="NADMA-SITREP-{public_id}.pdf"'},
    )


@router.get("/{incident_id}/sitrep-poster")
def export_incident_sitrep_poster(incident_id: str) -> StreamingResponse:
    """Generate and download creative AI Emergency Disaster Advisory & Warning Poster PDF."""
    from fastapi.responses import StreamingResponse
    from app.services.export_service import generate_sitrep_poster
    buf = generate_sitrep_poster(incident_id)
    public_id = _incident_public_id(incident_id)
    return StreamingResponse(
        buf,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="DISASTER-POSTER-{public_id}.pdf"'},
    )


@router.post("/{incident_id}/resolve", response_model=IncidentResponse)
def resolve_incident_endpoint(
    incident_id: str,
    payload: Optional[Dict[str, Any]] = None,
    current_user: Dict[str, Any] = Depends(require_permission("RESOLVE_INCIDENT")),
) -> IncidentResponse:
    """Mark an incident as Resolved, synthesize operational outcomes, and release deployed squads. Requires Lead Officer or Commander."""
    outcome_notes = (payload or {}).get("outcome_notes") or (payload or {}).get("outcomeNotes")
    resolver_name = (payload or {}).get("resolver_name") or (payload or {}).get("resolverName") or current_user.get("name")
    resolved = incident_service.resolve_incident(
        incident_id, outcome_notes=outcome_notes, resolver_name=resolver_name, current_user=current_user
    )
    return IncidentResponse.model_validate(resolved)


@router.patch("/{incident_id}", response_model=IncidentResponse)
def update_incident(
    incident_id: str,
    payload: IncidentUpdate,
    current_user: Dict[str, Any] = Depends(require_permission("MANAGE_INCIDENTS")),
) -> IncidentResponse:
    """Update details, severity, or verification status of an incident."""
    updated = incident_service.update_incident(incident_id, payload, current_user=current_user)
    return IncidentResponse.model_validate(updated)


@router.delete("/{incident_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_incident(
    incident_id: str,
    current_user: Dict[str, Any] = Depends(require_roles("NADMA Lead Officer")),
) -> None:
    """Delete an incident report. Superadmin (NADMA Lead Officer) restricted."""
    incident_service.delete_incident(incident_id)
    return None
