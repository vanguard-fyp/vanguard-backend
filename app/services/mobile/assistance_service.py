"""Citizen emergency assistance (Rescue / Medical) requests."""

import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, cast

from fastapi import HTTPException

from app.models.incident import AssistanceRequestCreate
from app.services.base import require_supabase, prepare_for_insert
from app.core.logger import logger

_ASSIST_PRIORITY = {
    "Medical Assistance": "Critical",
    "Rescue": "High",
    "Other": "Medium",
}


def list_assistance_requests(
    status_filter: Optional[str] = None,
    reporter_contact: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Retrieve citizen assistance requests, newest first.

    Joins disaster_types so the response always includes a human-readable
    `disaster_type` name alongside the UUID `disaster_type_id`.
    """
    supabase = require_supabase()
    try:
        query = (
            supabase.table("assistance_requests")
            .select("*, disaster_types(name)")
            .order("created_at", desc=True)
        )
        if status_filter:
            query = query.eq("status", status_filter)
        if reporter_contact:
            query = query.eq("reporter_contact", reporter_contact)
        res = query.execute()
        rows = [item for item in (res.data or []) if isinstance(item, dict)]
        for row in rows:
            dt_obj = row.pop("disaster_types", None)
            if isinstance(dt_obj, dict) and not row.get("disaster_type"):
                row["disaster_type"] = dt_obj.get("name")
        return rows
    except Exception as e:
        logger.error(f"Supabase assistance list error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


def create_assistance_request(
    payload: AssistanceRequestCreate,
    current_user: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Create a citizen emergency Rescue / Medical assistance request."""
    supabase = require_supabase()

    # Extract coordinates and disaster_type BEFORE prepare_for_insert, because
    # strip_virtual_fields removes "coordinates" (incidents use lat/lng columns).
    raw = payload.model_dump()
    coords = raw.pop("coordinates", None)
    disaster_type_name: Optional[str] = raw.pop("disaster_type", None)

    data = prepare_for_insert(raw)

    media_raw = raw.get("media_urls")
    if isinstance(media_raw, str):
        media: List[str] = [media_raw] if media_raw else []
    elif isinstance(media_raw, list):
        media = [str(url) for url in media_raw if url]
    else:
        media = []
    data["media_urls"] = media

    if coords:
        data["lat"] = coords[0]
        data["lng"] = coords[1]
    else:
        data.setdefault("lat", raw.get("lat", 3.0738))
        data.setdefault("lng", raw.get("lng", 101.5183))

    # Resolve disaster_type name → disaster_type_id UUID FK before inserting.
    if disaster_type_name:
        try:
            res = supabase.table("disaster_types").select("id").eq(
                "name", disaster_type_name
            ).limit(1).execute()
            if res.data:
                data["disaster_type_id"] = res.data[0]["id"]
            else:
                logger.warning(
                    f"create_assistance_request: unknown disaster type "
                    f"'{disaster_type_name}' — field omitted."
                )
        except Exception as e:
            logger.warning(f"disaster_type lookup error: {e} — field omitted.")

    data.setdefault("request_type", "Rescue")
    data.setdefault("status", "Pending")
    data.setdefault("priority", _ASSIST_PRIORITY.get(data.get("request_type", "Rescue"), "High"))

    user_id = (current_user or {}).get("id")
    if user_id and not data.get("reported_by_user_id"):
        data["reported_by_user_id"] = user_id

    # Sequential display_id SOS-YYYY-NNN
    if not data.get("display_id"):
        try:
            curr_year = datetime.now(timezone.utc).year
            prefix = f"SOS-{curr_year}-"
            existing = supabase.table("assistance_requests").select("display_id").ilike("display_id", f"{prefix}%").execute()
            max_num = 0
            for row in (existing.data or []):
                d_id = (row or {}).get("display_id") or ""
                if d_id.startswith(prefix):
                    tail = d_id[len(prefix):]
                    if tail.isdigit():
                        max_num = max(max_num, int(tail))
            data["display_id"] = f"{prefix}{max_num + 1:03d}"
        except Exception:
            import uuid
            data["display_id"] = f"SOS-{datetime.now(timezone.utc).year}-{uuid.uuid4().hex[:4].upper()}"

    try:
        res = supabase.table("assistance_requests").insert(data).execute()
        if not res.data:
            raise HTTPException(status_code=500, detail="Failed to create assistance request")
        return cast(Dict[str, Any], {**data, **res.data[0]})
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Supabase assistance create error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


def update_assistance_status(
    request_id: str,
    new_status: str,
    linked_incident_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Update the status of an assistance request (web Rescue Ops close-loop).

    Accepts either the internal id or the public display_id (SOS-YYYY-NNN).
    """
    supabase = require_supabase()
    valid = {"Pending", "Acknowledged", "Dispatched", "Resolved", "Cancelled"}
    if new_status not in valid:
        raise HTTPException(status_code=422, detail=f"Invalid status '{new_status}'")

    # `id` is a UUID column: querying it with a display id (SOS-YYYY-NNN)
    # makes Postgres raise before the display_id fallback runs, so pick the
    # column from the shape of the value.
    try:
        uuid.UUID(request_id)
        column, op = "id", "eq"
    except ValueError:
        column, op = "display_id", "ilike"

    row = None
    try:
        query = supabase.table("assistance_requests").select("*")
        query = query.eq(column, request_id) if op == "eq" else query.ilike(column, request_id)
        res = query.limit(1).execute()
        if res.data:
            row = res.data[0]
    except Exception as e:
        logger.error(f"Assistance lookup error: {e}")
        raise HTTPException(status_code=500, detail=str(e))

    if not row:
        raise HTTPException(status_code=404, detail=f"Assistance request {request_id} not found")

    update: Dict[str, Any] = {"status": new_status, "updated_at": datetime.now(timezone.utc).isoformat()}
    if linked_incident_id:
        update["linked_incident_id"] = linked_incident_id
    try:
        res = supabase.table("assistance_requests").update(update).eq("id", row["id"]).execute()
        if not res.data:
            raise HTTPException(status_code=500, detail="Failed to update assistance request")
        return cast(Dict[str, Any], {**row, **res.data[0]})
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Assistance status update error: {e}")
        raise HTTPException(status_code=500, detail=str(e))
