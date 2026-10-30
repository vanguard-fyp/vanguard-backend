from typing import Any, Dict, List, cast
import uuid
from fastapi import HTTPException

from app.models.notification import NotificationCreate
from app.services.base import get_myr_now_iso, prepare_for_insert, require_supabase
from app.core.logger import logger

_UNAVAILABLE = "Notifications are temporarily unavailable"


def list_notifications(user_id: str, unread_only: bool = False, limit: int = 50) -> List[Dict[str, Any]]:
    """The user's notifications, newest first."""
    supabase = require_supabase()
    try:
        query = (
            supabase.table("notifications").select("*").eq("user_id", user_id)
            .order("created_at", desc=True).limit(limit)
        )
        if unread_only:
            query = query.eq("is_read", False)
        return cast(List[Dict[str, Any]], query.execute().data or [])
    except Exception as e:
        logger.error(f"Supabase notifications list error: {e}")
        raise HTTPException(status_code=503, detail=_UNAVAILABLE) from e


def mark_notification_as_read(user_id: str, notification_id: str, is_read: bool = True) -> Dict[str, Any]:
    """Mark one of the user's notifications read (or unread)."""
    supabase = require_supabase()
    try:
        res = (
            supabase.table("notifications").update({"is_read": is_read})
            .eq("id", notification_id).eq("user_id", user_id).execute()
        )
    except Exception as e:
        logger.error(f"Failed to mark notification {notification_id} as read: {e}")
        raise HTTPException(status_code=503, detail=_UNAVAILABLE) from e
    if not res.data:
        raise HTTPException(status_code=404, detail="Notification not found")
    return cast(Dict[str, Any], res.data[0])


def mark_all_notifications_as_read(user_id: str) -> Dict[str, Any]:
    """Mark all of the user's unread notifications read."""
    supabase = require_supabase()
    try:
        res = (
            supabase.table("notifications").update({"is_read": True})
            .eq("user_id", user_id).eq("is_read", False).execute()
        )
    except Exception as e:
        logger.error(f"Failed to mark all notifications as read: {e}")
        raise HTTPException(status_code=503, detail=_UNAVAILABLE) from e
    return {"status": "success", "marked_read_count": len(res.data or [])}


def create_notification(payload: NotificationCreate) -> Dict[str, Any]:
    """Insert a new system notification for its target user."""
    supabase = require_supabase()
    if not payload.user_id:
        raise HTTPException(status_code=422, detail="user_id (the recipient) is required")
    data = prepare_for_insert(payload.model_dump())
    data["id"] = str(uuid.uuid4())
    data["created_at"] = data.get("created_at") or get_myr_now_iso()
    try:
        res = supabase.table("notifications").insert(data).execute()
    except Exception as e:
        logger.error(f"Failed to insert notification: {e}")
        raise HTTPException(status_code=503, detail=_UNAVAILABLE) from e
    if not res.data:
        raise HTTPException(status_code=503, detail=_UNAVAILABLE)
    return cast(Dict[str, Any], res.data[0])
