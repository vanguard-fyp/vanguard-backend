from typing import Any, Dict, List, Literal, Optional
from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field

from app.core.security import get_sos_reporter, get_authenticated_user, require_approver, require_permission
from app.models.common import SeverityLevel
from app.models.notification import (
    NotificationCreate,
    NotificationResponse,
    NotificationUpdate,
)
from app.services.notification import notification_service, push_service
from app.services.mobile import mobile_service

router = APIRouter(prefix="/notifications", tags=["Notifications & System Alerts"])


@router.post("/register-device", response_model=Dict[str, Any], status_code=status.HTTP_201_CREATED)
def register_device_token(
    payload: Dict[str, Any],
    current_user: Optional[Dict[str, Any]] = Depends(get_sos_reporter),
) -> Dict[str, Any]:
    """Register / upsert an FCM device token for push notification fan-out.
    The owner comes from the verified token, never the request body; a device
    with no valid sign-in is registered without an owner."""
    return mobile_service.register_device_token(
        token=payload.get("token") or payload.get("fcm_token") or "",
        platform=payload.get("platform", "android"),
        user_id=str(current_user["id"]) if current_user else None,
        # Optional, with the citizen's consent: used to target area alerts.
        lat=payload.get("lat"),
        lng=payload.get("lng"),
        state=payload.get("state"),
        district=payload.get("district"),
        clear_location=bool(payload.get("clear_location")),
    )


@router.post("/unregister-device", response_model=Dict[str, Any])
def unregister_device_token(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Stop pushes to a device (logout, or the citizen turned notifications off)."""
    return mobile_service.unregister_device_token(payload.get("token") or payload.get("fcm_token") or "")


class WarningsRequest(BaseModel):
    token: str = Field(min_length=1, max_length=4096)  # in the body, not the URL
    limit: int = Field(20, ge=1, le=50)


@router.post("/warnings", response_model=List[Dict[str, Any]])
def citizen_warnings(body: WarningsRequest) -> List[Dict[str, Any]]:
    """AI early warnings sent to this device's area (public, like announcements).
    Advisory only: they are AI predictions, not official orders."""
    return push_service.citizen_warnings(token=body.token, limit=body.limit)


# --- Citizen push jobs -----------------
class PushTarget(BaseModel):
    type: Literal["State", "District", "Radius", "All"]
    state: Optional[str] = Field(None, max_length=60)
    districts: List[str] = Field(default_factory=list, max_length=50)
    lat: Optional[float] = Field(None, ge=-90, le=90)
    lng: Optional[float] = Field(None, ge=-180, le=180)
    radius_km: Optional[float] = Field(None, gt=0, le=500)


class ManualPushRequest(BaseModel):
    title: str = Field(min_length=3, max_length=120)
    body: str = Field(min_length=3, max_length=480)
    severity: Optional[SeverityLevel] = None
    target: PushTarget


@router.get("/push/status", response_model=Dict[str, Any])
def push_status(
    current_user: Dict[str, Any] = Depends(require_permission("BROADCAST_ALERTS")),
) -> Dict[str, Any]:
    """How queued pushes reach the worker (off / http / pubsub). No secrets."""
    return push_service.status()


@router.get("/push-jobs", response_model=List[Dict[str, Any]])
def list_push_jobs(
    kind: Optional[Literal["announcement", "prediction", "manual"]] = Query(None),
    limit: int = Query(50, ge=1, le=200),
    current_user: Dict[str, Any] = Depends(require_permission("BROADCAST_ALERTS")),
) -> List[Dict[str, Any]]:
    """Recent push jobs with their delivery counts (written by the worker)."""
    return push_service.list_jobs(limit=limit, kind=kind)


@router.post("/push-jobs", response_model=Dict[str, Any], status_code=status.HTTP_201_CREATED)
def create_push_job(
    body: ManualPushRequest,
    current_user: Dict[str, Any] = Depends(require_approver("BROADCAST_ALERTS")),
) -> Dict[str, Any]:
    """Queue a push directly (e.g. a test to one district). State/District
    targets are validated against the canonical administrative areas."""
    from app.services.announcement.announcement_service import canonicalise_targets

    t = body.target
    state, districts = t.state, t.districts
    if t.type in ("State", "District"):
        canonical = canonicalise_targets(t.type, t.state, t.districts)
        state, districts = canonical["target_state"], canonical["target_districts"]
    try:
        target = push_service.build_target(
            t.type, state=state, districts=districts, lat=t.lat, lng=t.lng, radius_km=t.radius_km
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return push_service.create_manual(
        title=body.title, body=body.body, target=target, severity=body.severity, user=current_user
    )


@router.post("/push-jobs/{job_id}/retry", response_model=Dict[str, Any])
def retry_push_job(
    job_id: str,
    current_user: Dict[str, Any] = Depends(require_approver("BROADCAST_ALERTS")),
) -> Dict[str, Any]:
    """Hand a queued or failed job to the worker again."""
    return push_service.retry(job_id)


@router.post("/push-jobs/{job_id}/cancel", response_model=Dict[str, Any])
def cancel_push_job(
    job_id: str,
    current_user: Dict[str, Any] = Depends(require_approver("BROADCAST_ALERTS")),
) -> Dict[str, Any]:
    """Cancel a job the worker has not started sending."""
    return push_service.cancel(job_id)


@router.get("", response_model=List[NotificationResponse])
def get_notifications(
    unread_only: bool = Query(False, description="Filter only unread notifications"),
    limit: int = Query(50, ge=1, le=100),
    current_user: Dict[str, Any] = Depends(get_authenticated_user),
) -> List[NotificationResponse]:
    """The signed-in user's notifications, newest first."""
    raw = notification_service.list_notifications(str(current_user["id"]), unread_only=unread_only, limit=limit)
    return [NotificationResponse.model_validate(n) for n in raw]


@router.post("", response_model=NotificationResponse, status_code=status.HTTP_201_CREATED)
def create_notification(
    payload: NotificationCreate,
    current_user: Dict[str, Any] = Depends(require_permission("BROADCAST_ALERTS")),
) -> NotificationResponse:
    """Send a system notification to one user (officers with broadcast permission)."""
    created = notification_service.create_notification(payload)
    return NotificationResponse.model_validate(created)


@router.patch("/{notification_id}/read", response_model=Dict[str, Any])
def mark_notification_read(
    notification_id: str,
    payload: Optional[NotificationUpdate] = None,
    current_user: Dict[str, Any] = Depends(get_authenticated_user),
) -> Dict[str, Any]:
    """Mark one of the signed-in user's notifications as read or unread."""
    is_read = payload.is_read if (payload is not None and payload.is_read is not None) else True
    return notification_service.mark_notification_as_read(str(current_user["id"]), notification_id, is_read=is_read)


@router.post("/read-all", response_model=Dict[str, Any])
def mark_all_read(current_user: Dict[str, Any] = Depends(get_authenticated_user)) -> Dict[str, Any]:
    """Mark all of the signed-in user's notifications as read."""
    return notification_service.mark_all_notifications_as_read(str(current_user["id"]))
