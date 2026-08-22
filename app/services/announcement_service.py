from datetime import datetime, timezone
from typing import Any, Dict, List, cast
from fastapi import HTTPException

from app.models.announcement import AnnouncementCreate, AnnouncementUpdate
from app.services.base import require_supabase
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
    data = payload.model_dump(by_alias=True)
    if "id" not in data or not data["id"]:
        count_res = supabase.table("announcements").select("id", count="exact").execute()
        count = (count_res.count or 0) + 1
        data["id"] = f"ANN-2026-{count + 100:03d}"
    data["timestamp"] = data.get("timestamp") or datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S+08")
    data["active"] = data.get("active", True)

    try:
        res = supabase.table("announcements").insert(data).execute()
        if not res.data:
            raise HTTPException(status_code=500, detail="Failed to create announcement in database")
        clear_cache()
        logger.info(f"Published emergency alert {data['id']}: {payload.title}")
        return cast(Dict[str, Any], res.data[0])
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Supabase announcement create error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


def update_announcement(announcement_id: str, payload: AnnouncementUpdate) -> Dict[str, Any]:
    """Update announcement details or toggle active status."""
    supabase = require_supabase()
    data = {k: v for k, v in payload.model_dump(by_alias=True).items() if v is not None}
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
