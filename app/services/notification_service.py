from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, cast
import uuid
from fastapi import HTTPException

from app.models.notification import NotificationCreate, NotificationUpdate
from app.services.base import require_supabase, prepare_for_insert, to_snake_case_dict
from app.core.logger import logger


def list_notifications(unread_only: bool = False, limit: int = 50) -> List[Dict[str, Any]]:
    """Retrieve notifications, ordered newest first."""
    supabase = require_supabase()
    try:
        query = supabase.table("notifications").select("*").order("created_at", desc=True).limit(limit)
        if unread_only:
            query = query.eq("is_read", False)
        res = query.execute()
        return cast(List[Dict[str, Any]], res.data or [])
    except Exception as e:
        logger.error(f"Supabase notifications list error: {e}")
        return []


def mark_notification_as_read(notification_id: str, is_read: bool = True) -> Dict[str, Any]:
    """Toggle or mark a specific notification as read."""
    supabase = require_supabase()
    try:
        res = supabase.table("notifications").update({"is_read": is_read}).eq("id", notification_id).execute()
        if res.data and len(res.data) > 0:
            return cast(Dict[str, Any], res.data[0])
        return {"id": notification_id, "is_read": is_read}
    except Exception as e:
        logger.error(f"Failed to mark notification {notification_id} as read: {e}")
        return {"id": notification_id, "is_read": is_read}


def mark_all_notifications_as_read() -> Dict[str, Any]:
    """Mark all active notifications as read."""
    supabase = require_supabase()
    try:
        res = supabase.table("notifications").update({"is_read": True}).eq("is_read", False).execute()
        updated_count = len(res.data) if res.data else 0
        return {"status": "success", "marked_read_count": updated_count}
    except Exception as e:
        logger.error(f"Failed to mark all notifications as read: {e}")
        return {"status": "success", "marked_read_count": 0}


def create_notification(payload: NotificationCreate) -> Dict[str, Any]:
    """Insert a new system notification."""
    supabase = require_supabase()
    data = prepare_for_insert(payload.model_dump())
    if "id" not in data or not data["id"]:
        data["id"] = f"notif-{uuid.uuid4()}"
    data["created_at"] = data.get("created_at") or datetime.now(timezone.utc).isoformat()
    try:
        res = supabase.table("notifications").insert(data).execute()
        if res.data:
            return cast(Dict[str, Any], res.data[0])
        return data
    except Exception as e:
        logger.error(f"Failed to insert notification: {e}")
        return data
