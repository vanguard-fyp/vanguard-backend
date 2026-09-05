from datetime import datetime, timezone
from typing import Any, Dict, List, cast
import uuid
from fastapi import HTTPException

from app.models.announcement import AnnouncementCreate, AnnouncementUpdate
from app.services.base import require_supabase, to_snake_case_dict, prepare_for_insert, strip_virtual_fields
from app.core.cache import clear_cache
from app.core.logger import logger


def list_announcements() -> List[Dict[str, Any]]:
    """Retrieve all published disaster alerts, evacuation orders, and safety broadcasts."""
    supabase = require_supabase()
    try:
        res = supabase.table("announcements").select("*").order("timestamp", desc=True).execute()
        return cast(List[Dict[str, Any]], res.data or [])
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Supabase announcements list error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


def create_announcement(payload: AnnouncementCreate) -> Dict[str, Any]:
    """Publish an official emergency instruction or broadcast alert across public channels."""
    supabase = require_supabase()
    # prepare_for_insert strips None values, converts camelCase→snake_case,
    # and removes virtual fields like display_id that have no DB column.
    data = prepare_for_insert(payload.model_dump())
    if "id" not in data or not data["id"]:
        data["id"] = f"ANN-{uuid.uuid4().hex[:12].upper()}"
    data["timestamp"] = data.get("timestamp") or datetime.now(timezone.utc).isoformat()
    data["active"] = data.get("active", True)

    try:
        res = supabase.table("announcements").insert(data).execute()
        if not res.data:
            raise HTTPException(status_code=500, detail="Failed to create announcement in database")
        clear_cache()
        created_item = res.data[0]
        logger.info(f"Published emergency alert {created_item.get('id')}: {payload.title}")
        return cast(Dict[str, Any], created_item)
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Supabase announcement create error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


def update_announcement(announcement_id: str, payload: AnnouncementUpdate) -> Dict[str, Any]:
    """Update announcement details or toggle active status."""
    supabase = require_supabase()
    data = to_snake_case_dict({k: v for k, v in payload.model_dump().items() if v is not None})
    try:
        res = supabase.table("announcements").update(data).eq("id", announcement_id).execute()
        if not res.data:
            raise HTTPException(status_code=404, detail=f"Announcement {announcement_id} not found")
        clear_cache()
        logger.info(f"Updated announcement {announcement_id}: {data}")
        return cast(Dict[str, Any], res.data[0])
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Supabase announcement update error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


def delete_announcement(announcement_id: str) -> None:
    """Delete or withdraw an official public announcement."""
    supabase = require_supabase()
    try:
        supabase.table("announcements").delete().eq("id", announcement_id).execute()
        clear_cache()
        logger.info(f"Deleted announcement {announcement_id}")
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Supabase announcement delete error: {e}")
        raise HTTPException(status_code=500, detail=str(e))
