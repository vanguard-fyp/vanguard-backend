from typing import Any, Dict, List
from fastapi import APIRouter, Query, status

from app.models.notification import (
    NotificationCreate,
    NotificationResponse,
    NotificationUpdate,
)
from app.services import notification_service

router = APIRouter(prefix="/notifications", tags=["Notifications & System Alerts"])


@router.get("", response_model=List[NotificationResponse])
def get_notifications(
    unread_only: bool = Query(False, description="Filter only unread notifications"),
    limit: int = Query(50, ge=1, le=100),
) -> List[NotificationResponse]:
    """Retrieve chronologically ordered system alert notifications."""
    raw = notification_service.list_notifications(unread_only=unread_only, limit=limit)
    return [NotificationResponse.model_validate(n) for n in raw]


@router.post("", response_model=NotificationResponse, status_code=status.HTTP_201_CREATED)
def create_notification(payload: NotificationCreate) -> NotificationResponse:
    """Trigger a new system alert notification."""
    created = notification_service.create_notification(payload)
    return NotificationResponse.model_validate(created)


@router.patch("/{notification_id}/read", response_model=Dict[str, Any])
def mark_notification_read(
    notification_id: str,
    payload: NotificationUpdate,
) -> Dict[str, Any]:
    """Mark a specific notification as read or unread."""
    is_read = payload.isRead if payload.isRead is not None else True
    return notification_service.mark_notification_as_read(notification_id, is_read=is_read)


@router.post("/read-all", response_model=Dict[str, Any])
def mark_all_read() -> Dict[str, Any]:
    """Mark all active notifications as read."""
    return notification_service.mark_all_notifications_as_read()
