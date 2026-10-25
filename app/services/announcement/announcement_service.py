from typing import Any, Dict, List, Optional, Tuple, cast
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


def list_announcements_page(
    *,
    limit: int,
    offset: int,
    active: Optional[bool] = None,
    search: Optional[str] = None,
    category: Optional[str] = None,
    severity: Optional[str] = None,
    sort: str = "latest",
) -> Tuple[List[Dict[str, Any]], int]:
    """Server-side page and filtered total.

    ``sort``: ``latest`` (issued_at desc) or ``active`` (active first, then
    latest). Ties are broken by id so pages are stable.
    """
    from app.services.pagination import paginate, search_term

    supabase = require_supabase()
    term = search_term(search)

    def build(q: Any) -> Any:
        if active is not None:
            q = q.eq("active", active)
        if category:
            q = q.eq("category", category)
        if severity:
            q = q.eq("severity", severity)
        if term:
            q = q.or_(f"title.ilike.%{term}%,content.ilike.%{term}%,target_state.ilike.%{term}%")
        return q

    order = [("issued_at", True), ("id", True)]
    if sort == "active":
        order = [("active", True), *order]
    rows, total = paginate(supabase, "announcements", "*", build, order=order, limit=limit, offset=offset)
    return [_enrich_with_issuer(supabase, r) for r in rows], total


def list_announcements(active: Optional[bool] = None) -> List[Dict[str, Any]]:
    """Retrieve published disaster alerts, evacuation orders, and safety broadcasts.

    ``active=True`` leaves out retracted ones (the citizen app asks for this).
    """
    supabase = require_supabase()
    try:
        q = supabase.table("announcements").select("*")
        if active is not None:
            q = q.eq("active", active)
        res = q.order("issued_at", desc=True).execute()
        return [_enrich_with_issuer(supabase, item) for item in (res.data or [])]
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Supabase announcements list error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


def canonicalise_targets(
    target_type: Optional[str], target_state: Optional[str], target_districts: Optional[List[str]]
) -> Dict[str, Any]:
    """Validate announcement targeting against canonical administrative_areas.

    Returns {"target_state": <canonical state>, "target_districts": [<canonical districts>]}
    for State/District targeting. Raises 422 for unknown state/district or a district
    outside the state, and 503 when administrative data is unavailable (never guesses).
    """
    from app.services.geo import administrative_area_service as aas

    if target_type == "Radius":
        return {"target_state": None, "target_districts": []}
    areas = aas._cached_areas()
    if not areas:
        raise HTTPException(status_code=503, detail="Administrative area data is unavailable; targeting cannot be validated.")
    norm = aas._norm_name
    states: dict[str, str] = {norm(a.get("state")): str(a["state"]) for a in areas if a.get("state")}
    if not target_state or norm(target_state) not in states:
        raise HTTPException(status_code=422, detail=f"Unknown target state '{target_state}'.")
    canonical_state = states[norm(target_state)]
    in_state: dict[str, str] = {
        norm(a.get("district")): str(a["district"])
        for a in areas
        if a.get("district") and norm(a.get("state")) == norm(target_state)
    }
    districts: List[str] = []
    if target_type == "District":
        if not target_districts:
            raise HTTPException(status_code=422, detail="Select at least one target district.")
        unknown = [d for d in target_districts if norm(d) not in in_state]
        if unknown:
            raise HTTPException(
                status_code=422,
                detail=f"District(s) not in {canonical_state}: {', '.join(unknown)}",
            )
        districts = sorted({in_state[norm(d)] for d in target_districts})
    return {"target_state": canonical_state, "target_districts": districts}


def create_announcement(payload: AnnouncementCreate, issuer: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Publish an official emergency instruction or broadcast alert.

    The issuer is the authenticated approver (never a client-supplied id) and
    State/District targets are validated against canonical administrative areas.
    """
    supabase = require_supabase()
    raw = payload.model_dump(by_alias=False)
    if issuer is not None:
        raw["issued_by_user_id"] = str(issuer.get("id"))
    raw.update(canonicalise_targets(raw.get("target_type") or "District", raw.get("target_state"), raw.get("target_districts")))
    data = _build_db_payload(raw)
    if raw.get("target_type") != "Radius":
        data["target_districts"] = raw.get("target_districts") or []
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
        if payload.notify_citizens:
            _queue_push(created, update=False, created_by=data.get("issued_by_user_id"))
        return created
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Supabase announcement create error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


def _queue_push(ann: Dict[str, Any], *, update: bool, created_by: Optional[str]) -> None:
    """Queue the citizen push; the push worker sends it (never blocks publishing)."""
    from app.services.notification import push_service

    job = push_service.push_for_announcement(ann, update=update, created_by=created_by)
    ann["push_job"] = (
        {"id": job.get("id"), "status": job.get("status"), "mode": push_service.dispatch_mode()} if job else None
    )


def update_announcement(
    announcement_id: str, payload: AnnouncementUpdate, editor: Optional[Dict[str, Any]] = None
) -> Dict[str, Any]:
    """Update announcement details or toggle active status.

    ``notify_citizens`` re-sends the announcement to citizens as "Update: ...";
    it may be the only field (re-send without changes)."""
    supabase = require_supabase()
    editor_id = str(editor.get("id")) if editor else None
    raw = payload.model_dump(by_alias=False)
    raw.pop("issued_by_user_id", None)  # issuer is immutable after publication
    if raw.get("target_state") is not None or raw.get("target_districts") is not None:
        existing = (supabase.table("announcements").select("target_type, target_state, target_districts")
                    .eq("id", announcement_id).limit(1).execute().data or [{}])[0]
        merged_type = raw.get("target_type") or existing.get("target_type") or "District"
        raw.update(canonicalise_targets(
            merged_type,
            raw.get("target_state") or existing.get("target_state"),
            raw.get("target_districts") if raw.get("target_districts") is not None else existing.get("target_districts"),
        ))
    data = _build_db_payload(raw)
    if not data and not payload.notify_citizens:
        raise HTTPException(status_code=422, detail="No valid fields to update")
    try:
        if payload.notify_citizens:
            data["updated_at"] = get_myr_now_iso()  # each re-send is a new push version
        res =supabase.table("announcements").update(data).eq("id", announcement_id).execute()
        if not res.data:
            raise HTTPException(status_code=404, detail=f"Announcement {announcement_id} not found")
        clear_cache()
        updated = _enrich_with_issuer(supabase, res.data[0])
        logger.info(f"Updated announcement {announcement_id}: {list(data.keys())}")
        if payload.notify_citizens:
            _queue_push(updated, update=True, created_by=editor_id)
        return updated
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Supabase announcement update error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


def delete_announcement(announcement_id: str) -> None:
    """Soft-delete a public announcement by deactivating it (sets active=False).

    The row is kept in the database for audit purposes; it is simply hidden from
    active listings. Use active=False to filter it out in list queries.
    """
    supabase = require_supabase()
    try:
        now = get_myr_now_iso()
        supabase.table("announcements").update({
            "active": False,
            "updated_at": now,
        }).eq("id", announcement_id).execute()
        clear_cache()
        logger.info(f"Soft-deleted announcement {announcement_id} (active=False)")
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Supabase announcement soft-delete error: {e}")
        raise HTTPException(status_code=500, detail=str(e))
