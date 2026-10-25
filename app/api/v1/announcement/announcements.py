from typing import Any, Dict, List, Literal, Optional, Union

from fastapi import APIRouter, Depends, Query, status
from pydantic import BaseModel, Field

from app.core.security import require_approver, require_permission
from app.models.announcement import AnnouncementCreate, AnnouncementResponse, AnnouncementUpdate
from app.models.common.common import DEFAULT_PAGE_LIMIT, MAX_PAGE_LIMIT, Page
from app.services import announcement_service

router = APIRouter(prefix="/announcements", tags=["Public Communication & Broadcast Alerts"])


@router.get("", response_model=Union[List[AnnouncementResponse], Page[AnnouncementResponse]])
def list_announcements(
    paginated: bool = Query(False),
    active: Optional[bool] = Query(None),
    search: Optional[str] = Query(None, max_length=100),
    category: Optional[str] = Query(None),
    severity: Optional[str] = Query(None),
    sort: Literal["latest", "active"] = Query("latest"),
    limit: int = Query(DEFAULT_PAGE_LIMIT, ge=1, le=MAX_PAGE_LIMIT),
    offset: int = Query(0, ge=0),
) -> Union[List[AnnouncementResponse], Page[AnnouncementResponse]]:
    """Published alerts (public: also read by the mobile app). ``paginated=true``
    returns a server-side page; the legacy array response is unchanged."""
    if paginated:
        rows, total = announcement_service.list_announcements_page(
            limit=limit, offset=offset, active=active, search=search,
            category=category, severity=severity, sort=sort,
        )
        return Page[AnnouncementResponse](
            items=[AnnouncementResponse.model_validate(r) for r in rows], total=total, limit=limit, offset=offset
        )
    return [
        AnnouncementResponse.model_validate(ann)
        for ann in announcement_service.list_announcements(active=active)
    ]


@router.post("", response_model=AnnouncementResponse, status_code=status.HTTP_201_CREATED)
def create_announcement(
    payload: AnnouncementCreate,
    current_user: Dict[str, Any] = Depends(require_approver("BROADCAST_ALERTS")),
) -> AnnouncementResponse:
    """Publish an alert. Publication is an explicit, authorised human action: the
    issuer is the authenticated officer and targets are validated against the
    canonical administrative areas."""
    created = announcement_service.create_announcement(payload, issuer=current_user)
    return AnnouncementResponse.model_validate(created)


class BroadcastDraftRequest(BaseModel):
    title: str = Field(min_length=3, max_length=200)
    category: Literal["Emergency Alert", "Evacuation Order", "Safety Announcement"] = "Emergency Alert"
    severity: Literal["Critical", "High", "Medium", "Low"] = "High"
    target_state: Optional[str] = Field(None, max_length=60)
    target_districts: List[str] = Field(default_factory=list, max_length=20)


@router.post("/draft", response_model=Dict[str, Any])
def draft_announcement(
    body: BroadcastDraftRequest,
    current_user: Dict[str, Any] = Depends(require_permission("BROADCAST_ALERTS")),
) -> Dict[str, Any]:
    """Suggest message content for a broadcast being composed (nothing is published).
    The AI writes it from the title, targets and real incidents/shelters; a standard
    hazard template is returned when the AI is unavailable (``source`` says which)."""
    from app.services.announcement.draft_service import draft_broadcast

    return draft_broadcast(
        title=body.title, category=body.category, severity=body.severity,
        target_state=body.target_state, target_districts=body.target_districts,
    )


@router.patch("/{announcement_id}", response_model=AnnouncementResponse)
def update_announcement(
    announcement_id: str,
    payload: AnnouncementUpdate,
    current_user: Dict[str, Any] = Depends(require_approver("BROADCAST_ALERTS")),
) -> AnnouncementResponse:
    """Update announcement details or toggle active status. ``notify_citizens``
    re-sends it to phones in the target area as an update."""
    return AnnouncementResponse.model_validate(
        announcement_service.update_announcement(announcement_id, payload, editor=current_user)
    )


@router.delete("/{announcement_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_announcement(
    announcement_id: str,
    current_user: Dict[str, Any] = Depends(require_permission("BROADCAST_ALERTS")),
) -> None:
    """Withdraw an official public announcement."""
    announcement_service.delete_announcement(announcement_id)
    return None
