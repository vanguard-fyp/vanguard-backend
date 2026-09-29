from typing import Any, Dict, List, Optional, cast
import uuid
from fastapi import HTTPException

from app.models.announcement import AnnouncementCreate, AnnouncementUpdate
from app.services.base import (
    require_supabase,
    get_myr_now_iso,
)
from app.core.cache import clear_cache
from app.core.logger import logger

# DB columns that actually exist — used to strip phantom fields before insert/update
_ANNOUNCEMENT_DB_COLS = {
    "id", "display_id", "title", "category", "disaster_type_id",
    "target_type", "target_state", "target_districts",
    "lat", "lng", "radius_km", "severity", "content",
    "issued_by_user_id", "active", "issued_at", "expires_at", "updated_at",
}


def _build_db_payload(data: Dict[str, Any]) -> Dict[str, Any]:
    """Strip unknown columns; model fields are already snake_case matching DB columns."""
    out: Dict[str, Any] = {}
    for k, v in data.items():
        if v is None:
            continue
        if k in _ANNOUNCEMENT_DB_COLS:
            out[k] = v
    return out


def _enrich_with_issuer(supabase: Any, ann: Dict[str, Any]) -> Dict[str, Any]:
    """Attach issuer display name from issued_by_user_id → users.name."""
    user_id = ann.get("issued_by_user_id")
    if user_id:
        try:
            res = supabase.table("users").select("name").eq("id", user_id).limit(1).execute()
            if res.data:
                ann["issued_by"] = res.data[0].get("name", "NADMA Officer")
        except Exception:
            pass
    if not ann.get("issued_by"):
        ann["issued_by"] = "NADMA Malaysia"
    return ann


def list_announcements() -> List[Dict[str, Any]]:
    """Retrieve all published disaster alerts, evacuation orders, and safety broadcasts."""
    supabase = require_supabase()
    try:
        res = (
            supabase.table("announcements")
            .select("*")
            .order("issued_at", desc=True)
            .execute()
        )
        return [_enrich_with_issuer(supabase, item) for item in (res.data or [])]
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Supabase announcements list error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


def create_announcement(payload: AnnouncementCreate) -> Dict[str, Any]:
    """Publish an official emergency instruction or broadcast alert."""
    supabase = require_supabase()
    raw = payload.model_dump(by_alias=False)
    data = _build_db_payload(raw)
    if not data.get("issued_by_user_id"):
        raise HTTPException(status_code=422, detail="issued_by_user_id is required to publish an announcement")

    # Auto-generate display_id if not provided
    count_res = supabase.table("announcements").select("id", count="exact").execute()
    count = (count_res.count or 0) + 1
    year = get_myr_now_iso()[:4]
    data.setdefault("display_id", f"BCAST-{year}-{count:03d}")
    data.setdefault("issued_at", get_myr_now_iso())
    data.setdefault("active", True)
    # Ensure target_type has a value
    data.setdefault("target_type", "District")

    try:
        res = supabase.table("announcements").insert(data).execute()
        if not res.data:
            raise HTTPException(status_code=500, detail="Failed to create announcement in database")
        clear_cache()
        created = _enrich_with_issuer(supabase, res.data[0])
        logger.info(f"Published broadcast {created.get('display_id')}: {payload.title}")
        return cast(Dict[str, Any], created)
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Supabase announcement create error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


def update_announcement(announcement_id: str, payload: AnnouncementUpdate) -> Dict[str, Any]:
    """Update announcement details or toggle active status."""
    supabase = require_supabase()
    raw = payload.model_dump(by_alias=False)
    data = _build_db_payload(raw)
    if not data:
        raise HTTPException(status_code=422, detail="No valid fields to update")
    try:
        res = supabase.table("announcements").update(data).eq("id", announcement_id).execute()
        if not res.data:
            raise HTTPException(status_code=404, detail=f"Announcement {announcement_id} not found")
        clear_cache()
        updated = _enrich_with_issuer(supabase, res.data[0])
        logger.info(f"Updated announcement {announcement_id}: {list(data.keys())}")
        return cast(Dict[str, Any], updated)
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
