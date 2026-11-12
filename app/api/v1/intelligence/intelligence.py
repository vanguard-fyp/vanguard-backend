"""Disaster Intelligence API: ranked overview and emerging-hazard predictions."""

from __future__ import annotations

from typing import Any, Dict, List, Literal, cast

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query

from app.core.config import settings
from app.core.security import require_permission
from app.models.common.common import DEFAULT_PAGE_LIMIT, MAX_PAGE_LIMIT
from app.services.intelligence import overview as overview_service
from app.services.intelligence import prediction_service
from app.services.intelligence.contract import IntelligenceOverview

router = APIRouter(prefix="/intelligence", tags=["Disaster Intelligence"])


@router.get("/overview", response_model=IntelligenceOverview)
def get_overview(
    status: Literal["active", "resolved", "all"] = Query("active"),
    limit: int = Query(DEFAULT_PAGE_LIMIT, ge=1, le=MAX_PAGE_LIMIT),
    offset: int = Query(0, ge=0),
    current_user: Dict[str, Any] = Depends(require_permission("VIEW_ALL")),
) -> IntelligenceOverview:
    """Incidents with their latest persisted assessment, ranked by the backend
    (priority desc, confidence desc, occurred_at asc, display_id asc), paginated
    AFTER ranking so ranks are global."""
    return overview_service.get_overview(status, limit, offset)


@router.get("/events", response_model=List[Dict[str, Any]])
def list_wider_events(
    current_user: Dict[str, Any] = Depends(require_permission("VIEW_ALL")),
) -> List[Dict[str, Any]]:
    """Related active incidents grouped into wider events, each with a combined
    priority and the level its spread suggests. Advisory; changes nothing."""
    from app.services.intelligence.events import list_events

    return list_events()


@router.post("/assess-pending", response_model=Dict[str, Any])
def assess_pending_incidents(
    background_tasks: BackgroundTasks,
    include_stale: bool = Query(False, description="Also re-run assessments older than 6 h"),
    current_user: Dict[str, Any] = Depends(require_permission("MANAGE_INCIDENTS")),
) -> Dict[str, Any]:
    """Queue the analysis pipeline for every active incident that has no usable
    assessment (e.g. after seeding). Runs execute one at a time in the background."""
    from app.services.intelligence import pipeline

    result = pipeline.request_pending_assessments(requested_by=current_user.get("id"), include_stale=include_stale)
    if result["queued"]:
        background_tasks.add_task(pipeline.run_assessments, result["queued"])
    return {"queued": len(result["queued"]), "skipped": result["skipped"], "limit": result["limit"]}


@router.get("/predictions", response_model=List[Dict[str, Any]])
def list_predictions(
    limit: int = Query(50, ge=1, le=200),
    current_user: Dict[str, Any] = Depends(require_permission("VIEW_ALL")),
) -> List[Dict[str, Any]]:
    """Current AI-predicted emerging hazards (separate from reported incidents)."""
    return prediction_service.list_current(limit)


@router.get("/relief-centres", response_model=Dict[str, Any])
def list_relief_centres(
    state: str | None = Query(None, max_length=60),
    district: str | None = Query(None, max_length=100),
    current_user: Dict[str, Any] = Depends(require_permission("VIEW_ALL")),
) -> Dict[str, Any]:
    """Relief centres open now according to JKM, optionally for one state/district.
    ``available`` is false when the feed could not be read (unknown, not "none open")."""
    from app.services.intelligence import relief_centres as rc

    found = rc.centres()
    if found is None:
        return {"available": False, "source": rc.SOURCE, "centres": [], "summary": None}
    rows = rc.for_area(found, state, [district] if district else None) if state else found
    return {"available": True, "source": rc.SOURCE, "centres": rows, "summary": rc.summarise(rows),
            "nearly_full_pct": rc.NEARLY_FULL_PCT}


@router.get("/met-hazards", response_model=Dict[str, Any])
def get_met_hazards(
    current_user: Dict[str, Any] = Depends(require_permission("VIEW_ALL")),
) -> Dict[str, Any]:
    """National hazard watch: MET earthquakes (last 7 days) and heatwave status by
    district (MET criteria on forecast temperatures). Context only; each part says
    ``available: false`` when its source could not be read."""
    from app.services.intelligence import met_hazards

    return met_hazards.watch()


@router.get("/predictions/public", response_model=List[Dict[str, Any]])
def list_public_predictions(
    limit: int = Query(20, ge=1, le=50),
    current_user: Dict[str, Any] = Depends(require_permission("VIEW_PUBLIC_ALERTS")),
) -> List[Dict[str, Any]]:
    """AI early warnings for the citizen app: warning-level predictions only
    (the push threshold), with public fields only. Advisory, not confirmed."""
    return prediction_service.list_public(limit)


@router.post("/predictions/scan", response_model=Dict[str, Any])
def run_prediction_scan(
    current_user: Dict[str, Any] = Depends(require_permission("MANAGE_INCIDENTS")),
) -> Dict[str, Any]:
    """Start the prediction scan now, in the background ({"status": "started" | "running"}).

    The scan also runs on the server schedule (the PREDICTION_SCAN_INTERVAL_MINUTES
    admin setting); only one scan runs at a time. Poll GET /predictions/scan for the
    result. Disabled when ALLOW_MANUAL_PREDICTION_SCAN is false."""
    if not settings.ALLOW_MANUAL_PREDICTION_SCAN:
        raise HTTPException(status_code=403, detail="Manual prediction scans are disabled in this environment.")
    return prediction_service.start_scan()


@router.get("/predictions/accuracy", response_model=Dict[str, Any])
def prediction_accuracy(
    days: int = Query(30, ge=7, le=365),
    current_user: Dict[str, Any] = Depends(require_permission("VIEW_ALL")),
) -> Dict[str, Any]:
    """How early warnings compared with confirmed incidents: hits, misses, false
    alarms and warning time, overall, per hazard and per data source."""
    from app.services.intelligence.accuracy_service import accuracy_report

    return accuracy_report(days)


@router.get("/predictions/scan", response_model=Dict[str, Any])
def prediction_scan_status(
    current_user: Dict[str, Any] = Depends(require_permission("VIEW_ALL")),
) -> Dict[str, Any]:
    """Whether a scan is running, which data sources answered last time, and its result."""
    return prediction_service.scan_status()


@router.post("/predictions/{prediction_id}/dismiss", response_model=Dict[str, Any])
def dismiss_prediction(
    prediction_id: str,
    current_user: Dict[str, Any] = Depends(require_permission("MANAGE_INCIDENTS")),
) -> Dict[str, Any]:
    """Officer dismisses a prediction (kept for audit, hidden from the active list)."""
    from app.services.base import require_supabase

    supabase = require_supabase()
    res = (
        supabase.table("hazard_predictions")
        .update({"status": "dismissed", "reviewed_by_user_id": _uuid_or_none(current_user.get("id"))})
        .eq("id", prediction_id)
        .eq("status", "active")
        .execute()
    )
    if not res.data:
        raise HTTPException(status_code=404, detail="Active prediction not found")
    return cast(Dict[str, Any], res.data[0])


@router.post("/predictions/{prediction_id}/promote", response_model=Dict[str, Any])
def promote_prediction(
    prediction_id: str,
    incident_id: str = Query(..., description="The incident that was created from this prediction"),
    current_user: Dict[str, Any] = Depends(require_permission("MANAGE_INCIDENTS")),
) -> Dict[str, Any]:
    """Mark a prediction as turned into an incident (kept for audit, hidden from
    the active list). Called only after the incident was actually created."""
    from app.services.base import require_supabase

    inc_uuid = _uuid_or_none(incident_id)
    if inc_uuid is None:
        raise HTTPException(status_code=422, detail="incident_id must be the created incident's UUID")
    supabase = require_supabase()
    res = (
        supabase.table("hazard_predictions")
        .update({"status": "promoted", "promoted_incident_id": inc_uuid,
                 "reviewed_by_user_id": _uuid_or_none(current_user.get("id"))})
        .eq("id", prediction_id)
        .eq("status", "active")
        .execute()
    )
    if not res.data:
        raise HTTPException(status_code=404, detail="Active prediction not found")
    return cast(Dict[str, Any], res.data[0])


def _uuid_or_none(value: Any) -> str | None:
    import uuid

    try:
        return str(uuid.UUID(str(value)))
    except (ValueError, TypeError):
        return None
