from fastapi.responses import StreamingResponse
from typing import Any, Dict, List, Optional, Union
from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    File,
    Header,
    HTTPException,
    Query,
    Response,
    UploadFile,
    status,
)
from pydantic import BaseModel

from app.models.incident import (
    AssistanceRequestCreate,
    AssistanceRequestResponse,
    AssistanceStatusUpdate,
    EvacuationRouteResponse,
    IncidentCreate,
    IncidentResponse,
    IncidentUpdate,
)
from app.models.common.common import DEFAULT_PAGE_LIMIT, MAX_PAGE_LIMIT, Page
from app.models.incident.incident import FACT_FIELDS, IncidentAnalysisRef
from app.services import incident_service, mobile_service
from app.services.incident import media_service
from app.services.intelligence import pipeline as analysis_pipeline
from app.services.intelligence import repository as assessment_repo
from app.services.intelligence.contract import IncidentAssessment
from app.core.security import ROLE_PERMISSIONS, get_current_user, get_authenticated_user, get_sos_reporter, require_roles, require_permission

router = APIRouter(prefix="/incidents", tags=["Incidents & Situational Intelligence"])



@router.get("/global", response_model=List[Dict[str, Any]])
def list_global_disasters(
    response: Response,
    refresh: bool = Query(False, description="Force refresh from external GDACS RSS feed")
) -> List[Dict[str, Any]]:
    """Retrieve live global disaster telemetry from GDACS (Earthquakes, Cyclones, Floods, Volcanoes).

    When the feed cannot be reached, the alerts from the last successful fetch
    are returned marked stale (X-Data-Stale / X-Data-Fetched-At); 503 only when
    there is nothing retained to show."""
    from app.services import gdacs_service
    events = gdacs_service.get_live_global_disasters(force_refresh=refresh)
    feed = gdacs_service.gdacs_status()
    if not feed["available"]:
        if not events:
            raise HTTPException(status_code=503, detail="The global alert feed is unavailable and no earlier alerts are retained")
        response.headers["X-Data-Stale"] = "true"
        if feed.get("fetched_at"):
            response.headers["X-Data-Fetched-At"] = str(feed["fetched_at"])
    return events


# NOTE: registered before the dynamic `/{incident_id}` route.

@router.get("/insights", response_model=Dict[str, Any])
def get_incident_insights(
    scope: str = Query("local", pattern="^(local|global)$", description="'local' (Malaysia, near the caller) or 'global' (GDACS)"),
    lat: Optional[float] = Query(None, ge=-90, le=90, description="Caller latitude (local scope)"),
    lng: Optional[float] = Query(None, ge=-180, le=180, description="Caller longitude (local scope)"),
    q: Optional[str] = Query(None, max_length=100, description="Optional search filter"),
    radius_km: float = Query(25.0, ge=1, le=200, description="Nearby radius for the local scope"),
    current_user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    """AI situational summary for the mobile Incidents screen: summary, highlights,
    advice and risk level. Facts are computed deterministically; the LLM only
    phrases them (rule-based wording when the LLM is unavailable). Signed-in
    users only, since a cache miss can trigger an LLM call."""
    from app.services.incident import insight_service
    return insight_service.get_incident_insight(scope=scope, lat=lat, lng=lng, query=q, radius_km=radius_km)


# ─── Administrative Areas ───────────────────────

@router.get("/administrative-areas", response_model=List[Dict[str, Any]])
def list_administrative_areas(
    include_geometry: bool = Query(False, description="Include district boundary polygons (large)"),
) -> List[Dict[str, Any]]:
    """Canonical Malaysian administrative areas (state, district, codes, population), ordered by state, district."""
    from app.services.geo import administrative_area_service
    return administrative_area_service.list_administrative_areas(include_geometry=include_geometry)


# ─── Cities Search Index ──────────────────────────────────────────────────────

@router.get("/cities", response_model=List[Dict[str, Any]])
def list_cities() -> List[Dict[str, Any]]:
    """Return deduplicated geographic search index (districts with incidents) for the map search bar."""
    return incident_service.list_cities()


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

    Perimeters are synthesised from live incidents with known coordinates.
    A read failure returns 503 (not an empty list) so clients can show the
    hazard layer as unavailable instead of "no hazards".
    """
    try:
        return mobile_service.list_affected_areas(strict=True)
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Hazard zones are temporarily unavailable.",
        )


# ─── Citizen Emergency Assistance Requests (Rescue / Medical) ─────────────────

@router.get("/assistance-requests", response_model=List[AssistanceRequestResponse])
def list_assistance_requests(
    status: Optional[str] = Query(None, alias="status", description="Filter by status"),
    reporter_contact: Optional[str] = Query(None, description="Filter by reporter contact"),
    current_user: Dict[str, Any] = Depends(get_authenticated_user),
) -> List[AssistanceRequestResponse]:
    """List citizen emergency assistance (Rescue / Medical) requests."""
    rows = mobile_service.list_assistance_requests(status_filter=status, reporter_contact=reporter_contact, current_user=current_user)
    return [AssistanceRequestResponse.model_validate(r) for r in rows]


@router.post("/assistance-requests", response_model=AssistanceRequestResponse, status_code=status.HTTP_201_CREATED)
def create_assistance_request(
    payload: AssistanceRequestCreate,
    current_user: Optional[Dict[str, Any]] = Depends(get_sos_reporter),
) -> AssistanceRequestResponse:
    """Submit a citizen emergency Rescue or Medical assistance request. An
    unverifiable sign-in never blocks it: it is filed unlinked (as a guest)."""
    created = mobile_service.create_assistance_request(payload, current_user=current_user)
    return AssistanceRequestResponse.model_validate(created)


@router.patch("/assistance-requests/{request_id}/status", response_model=AssistanceRequestResponse)
def update_assistance_request_status(
    request_id: str,
    payload: AssistanceStatusUpdate,
    current_user: Dict[str, Any] = Depends(get_authenticated_user),
) -> AssistanceRequestResponse:
    """Update an assistance request's status (web Rescue Operations close-loop)."""
    updated = mobile_service.update_assistance_status(
        request_id,
        payload.status,
        linked_incident_id=payload.linked_incident_id,
        current_user=current_user,
        closure_reason=payload.closure_reason,
    )
    return AssistanceRequestResponse.model_validate(updated)


# ─── Incidents ────────────────────────────────────────────────────────────────

def _visible_to(row: Dict[str, Any], viewer: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Incidents are public; who reported one is not. Reporter details stay with
    officers and the reporter themself."""
    granted = ROLE_PERMISSIONS.get(str((viewer or {}).get("role")), set())
    own = viewer is not None and str(row.get("reported_by_user_id")) == str(viewer.get("id"))
    if own or "VIEW_ALL" in granted or "SUPERADMIN" in granted:
        return row
    return {**row, "reporter_name": None, "reporter_contact": None}


@router.get("", response_model=Union[List[IncidentResponse], Page[IncidentResponse]])
def list_incidents(
    severity: Optional[str] = Query(None, description="Filter by severity (Critical, High, Medium, Low)"),
    status: Optional[str] = Query(None, alias="status", description="Filter by status (Unverified, Verified, Responding, Resolved)"),
    district: Optional[str] = Query(None, description="Filter by district name"),
    search: Optional[str] = Query(None, max_length=100, description="Search title, location, district, display id (paginated mode)"),
    paginated: bool = Query(False, description="Opt in to the {items,total,limit,offset} envelope"),
    active_only: bool = Query(False, description="Exclude Resolved/Rejected (paginated mode)"),
    disaster_type: Optional[str] = Query(None, description="Disaster type name, e.g. Flood (paginated mode)"),
    limit: int = Query(DEFAULT_PAGE_LIMIT, ge=1, le=MAX_PAGE_LIMIT),
    offset: int = Query(0, ge=0),
    viewer: Optional[Dict[str, Any]] = Depends(get_sos_reporter),
) -> Union[List[IncidentResponse], Page[IncidentResponse]]:
    """List incidents. Legacy clients (mobile) get a plain array; pass
    ``paginated=true`` for a server-side page ordered by occurred_at desc, id desc."""
    if paginated:
        rows, total = incident_service.list_incidents_page(
            limit=limit, offset=offset, severity=severity, status_filter=status,
            district=district, search=search, active_only=active_only, disaster_type=disaster_type,
        )
        return Page[IncidentResponse](
            items=[IncidentResponse.model_validate(_visible_to(r, viewer)) for r in rows],
            total=total, limit=limit, offset=offset,
        )
    incidents = incident_service.list_incidents(severity=severity, status_filter=status, district=district)
    return [IncidentResponse.model_validate(_visible_to(item, viewer)) for item in incidents]


def _analysis_ref(model: Optional[IncidentAssessment]) -> Optional[IncidentAnalysisRef]:
    if model is None:
        return None
    return IncidentAnalysisRef(assessment_id=model.id, status=model.status, version=model.version)


@router.post("", response_model=IncidentResponse, status_code=status.HTTP_201_CREATED)
def create_incident(
    payload: IncidentCreate,
    background_tasks: BackgroundTasks,
    current_user: Dict[str, Any] = Depends(get_current_user),
) -> IncidentResponse:
    """Create an incident. The factual record is saved first; the canonical
    analysis pipeline is then queued in the background (``analysis`` in the
    response). A pipeline failure never affects the saved incident."""
    created = incident_service.create_incident(payload, current_user=current_user)
    response = IncidentResponse.model_validate(created)
    run = analysis_pipeline.safe_request_assessment(
        str(created["id"]), trigger="incident_created", requested_by=_user_uuid(current_user)
    )
    if run is not None:
        background_tasks.add_task(analysis_pipeline.run_assessment, run.id)
        response.analysis = _analysis_ref(run)
    return response


def _user_uuid(user: Dict[str, Any]) -> Optional[str]:
    """Return the user id only if it is a UUID (dev fallback ids are not FK-safe)."""
    import uuid as _uuid

    raw = str(user.get("id") or "")
    try:
        return str(_uuid.UUID(raw))
    except ValueError:
        return None


# ─── Incident media (private storage) ─────────────────────────────────────────

class MediaUploadResponse(BaseModel):
    ref: str
    content_type: str
    kind: str
    size_bytes: int
    uploaded_at: str


@router.post("/media", response_model=MediaUploadResponse, status_code=status.HTTP_201_CREATED)
async def upload_incident_media(
    file: UploadFile = File(...),
    current_user: Dict[str, Any] = Depends(require_permission("MANAGE_INCIDENTS")),
) -> MediaUploadResponse:
    """Upload ONE photo/video to the private incident media bucket.

    Returns a ``storage://`` reference to put in ``media_urls`` on create/update.
    Validates real content type (magic bytes) and size (10 MB image / 50 MB video).
    """
    limit = media_service.MAX_VIDEO_BYTES + 1
    data = await file.read(limit)
    if len(data) >= limit:
        raise HTTPException(status_code=413, detail="File too large.")
    result = media_service.upload_incident_media(data, file.content_type, _user_uuid(current_user))
    return MediaUploadResponse(**{k: result[k] for k in MediaUploadResponse.model_fields})


@router.get("/media-covers", response_model=Dict[str, str])
def get_incident_media_covers(
    current_user: Dict[str, Any] = Depends(require_permission("VIEW_ALL")),
) -> Dict[str, str]:
    """Latest photo of every incident for the officers' list (short-lived signed URLs).
    Separate from the public list, which must never expose private evidence."""
    return media_service.cover_photos(incident_service.list_incidents())


@router.get("/{incident_id}/media", response_model=List[Dict[str, Any]])
def get_incident_media(
    incident_id: str,
    current_user: Dict[str, Any] = Depends(require_permission("VIEW_ALL")),
) -> List[Dict[str, Any]]:
    """Viewable media for an incident: short-lived signed URLs for private files."""
    incident = incident_service.get_incident_by_id(incident_id)
    return media_service.resolve_media(list(incident.get("media_urls") or []))


# ─── Incident intelligence assessments ──────────────────

class AssessmentEnvelope(BaseModel):
    incident_id: str
    current: Optional[IncidentAssessment] = None
    last_usable: Optional[IncidentAssessment] = None
    priority_rank: Optional[int] = None
    ranked_incidents: int = 0


@router.get("/{incident_id}/assessment", response_model=AssessmentEnvelope)
def get_incident_assessment(
    incident_id: str,
    current_user: Dict[str, Any] = Depends(require_permission("VIEW_ALL")),
) -> AssessmentEnvelope:
    """Latest analysis run (any status) plus the latest usable one and the priority rank."""
    from app.services.base import require_supabase
    from app.services.intelligence.overview import get_rank

    supabase = require_supabase()
    incident = analysis_pipeline.load_incident(supabase, incident_id)
    if incident is None:
        raise HTTPException(status_code=404, detail=f"Incident {incident_id} not found")
    real_id = str(incident["id"])
    current = assessment_repo.to_model(assessment_repo.latest(supabase, real_id))
    usable = assessment_repo.to_model(assessment_repo.latest(supabase, real_id, assessment_repo.USABLE_STATUSES))
    rank, ranked_total = get_rank(real_id) if usable else (None, 0)
    return AssessmentEnvelope(
        incident_id=real_id, current=current, last_usable=usable,
        priority_rank=rank, ranked_incidents=ranked_total,
    )


@router.get("/{incident_id}/assessments", response_model=List[IncidentAssessment])
def list_incident_assessments(
    incident_id: str,
    limit: int = Query(20, ge=1, le=100),
    current_user: Dict[str, Any] = Depends(require_permission("VIEW_ALL")),
) -> List[IncidentAssessment]:
    """Assessment history (newest first) for audit and forecast-snapshot comparison."""
    from app.services.base import require_supabase

    supabase = require_supabase()
    incident = analysis_pipeline.load_incident(supabase, incident_id)
    if incident is None:
        raise HTTPException(status_code=404, detail=f"Incident {incident_id} not found")
    rows = assessment_repo.history(supabase, str(incident["id"]), limit)
    return [m for m in (assessment_repo.to_model(r) for r in rows) if m is not None]


@router.post("/{incident_id}/assessment", response_model=IncidentAssessment, status_code=status.HTTP_202_ACCEPTED)
def reassess_incident(
    incident_id: str,
    background_tasks: BackgroundTasks,
    response: Response,
    idempotency_key: Optional[str] = Header(None, alias="Idempotency-Key", max_length=100),
    current_user: Dict[str, Any] = Depends(require_permission("MANAGE_INCIDENTS")),
) -> IncidentAssessment:
    """Request a re-assessment. Returns the new run, or the run already in
    progress / previously created for the same Idempotency-Key (no duplicates).
    Re-assessment never dispatches, allocates or publishes anything."""
    model, created = analysis_pipeline.request_assessment(
        incident_id, trigger="manual_reassess",
        requested_by=_user_uuid(current_user), idempotency_key=idempotency_key,
    )
    if created:
        background_tasks.add_task(analysis_pipeline.run_assessment, model.id)
    else:
        response.status_code = status.HTTP_200_OK
    return model


@router.get("/{incident_id}", response_model=IncidentResponse)
def get_incident(
    incident_id: str, viewer: Optional[Dict[str, Any]] = Depends(get_sos_reporter)
) -> IncidentResponse:
    """Retrieve single incident details by ID."""
    incident = incident_service.get_incident_by_id(incident_id)
    return IncidentResponse.model_validate(_visible_to(incident, viewer))


def _incident_public_id(incident_id: str) -> str:
    """Resolve an incident's public-facing id (e.g. INC-2026-001) for use in filenames."""
    try:
        incident = incident_service.get_incident_by_id(incident_id)
        return incident.get("displayId") or incident.get("display_id") or incident_id
    except Exception:
        return incident_id


@router.get("/{incident_id}/logs", response_model=List[Dict[str, Any]])
def get_incident_logs(
    incident_id: str, current_user: Dict[str, Any] = Depends(require_permission("VIEW_ALL"))
) -> List[Dict[str, Any]]:
    """Retrieve the full operational audit log for a specific incident."""
    return incident_service.get_incident_logs(incident_id)


@router.get("/{incident_id}/sitrep-pdf")
def export_incident_sitrep_pdf(
    incident_id: str, current_user: Dict[str, Any] = Depends(require_permission("VIEW_ALL"))
) -> StreamingResponse:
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
def export_incident_sitrep_poster(
    incident_id: str, current_user: Dict[str, Any] = Depends(require_permission("VIEW_ALL"))
) -> StreamingResponse:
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
    background_tasks: BackgroundTasks,
    current_user: Dict[str, Any] = Depends(require_permission("MANAGE_INCIDENTS")),
) -> IncidentResponse:
    """Update details, severity, or verification status of an incident."""
    updated = incident_service.update_incident(incident_id, payload, current_user=current_user)
    response = IncidentResponse.model_validate(updated)
    changed = set(payload.model_dump(exclude_unset=True).keys())
    analysis_relevant = changed & {
        *FACT_FIELDS, "coordinates", "type", "state", "district", "field_verification", "disaster_level",
    }
    if analysis_relevant and updated.get("status") not in ("Rejected", "Archived", "Resolved"):
        run = analysis_pipeline.safe_request_assessment(
            str(updated["id"]), trigger="incident_updated", requested_by=_user_uuid(current_user)
        )
        if run is not None:
            background_tasks.add_task(analysis_pipeline.run_assessment, run.id)
            response.analysis = _analysis_ref(run)
    return response


@router.delete("/{incident_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_incident(
    incident_id: str,
    current_user: Dict[str, Any] = Depends(require_roles("NADMA Lead Officer")),
) -> None:
    """Delete an incident report. Superadmin (NADMA Lead Officer) restricted."""
    incident_service.delete_incident(incident_id)
    return None
