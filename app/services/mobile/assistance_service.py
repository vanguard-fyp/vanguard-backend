"""Citizen emergency assistance (Rescue / Medical) requests."""

import uuid
from datetime import timedelta
from typing import Any, Dict, List, Optional, Tuple, cast

from fastapi import HTTPException

from app.models.incident import AssistanceRequestCreate
from app.services.base import get_myr_now, get_myr_now_iso, prepare_for_insert, require_supabase
from app.core.logger import logger

OFFLINE_MAX_AGE = timedelta(days=3)

_ASSIST_PRIORITY = {
    "Medical Assistance": "Critical",
    "Rescue": "High",
    "Other": "Medium",
}


_WEB_OFFICERS = {"NADMA Lead Officer", "Disaster Management Officer"}


def _sos_actor(user: Optional[Dict[str, Any]]) -> Tuple[Dict[str, Any], bool]:
    """The verified caller and whether they are an officer (citizens see only their own SOS)."""
    if not user or not user.get("id") or user.get("auth_source") == "dev_fallback":
        raise HTTPException(status_code=401, detail="Authentication is required")
    if user.get("role") not in _WEB_OFFICERS | {"Citizen Reporter"}:
        raise HTTPException(status_code=403, detail="SOS access is unavailable for this role")
    return user, user.get("role") in _WEB_OFFICERS


def list_assistance_requests(
    status_filter: Optional[str] = None,
    reporter_contact: Optional[str] = None,
    current_user: Optional[Dict[str, Any]] = None,
) -> List[Dict[str, Any]]:
    """Retrieve citizen assistance requests, newest first.

    Joins disaster_types so the response always includes a human-readable
    `disaster_type` name alongside the UUID `disaster_type_id`.
    """
    actor, officer = _sos_actor(current_user)
    supabase = require_supabase()
    try:
        query = (
            supabase.table("assistance_requests")
            .select("*, disaster_types(name)")
            .order("created_at", desc=True)
        )
        if status_filter:
            query = query.eq("status", status_filter)
        if not officer:
            query = query.eq("reported_by_user_id", actor["id"])
        elif reporter_contact:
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
        raise HTTPException(status_code=503, detail="SOS requests are temporarily unavailable")


def _find_by_client_request_id(supabase: Any, client_request_id: str) -> Optional[Dict[str, Any]]:
    res = supabase.table("assistance_requests").select("*").eq("client_request_id", client_request_id).limit(1).execute()
    return cast(Dict[str, Any], res.data[0]) if res.data else None


def _existing_request(supabase: Any, client_request_id: str, user_id: Optional[str]) -> Optional[Dict[str, Any]]:
    """The SOS another route already delivered. A sensor can't say who sent it, so
    the phone's own copy links it to the account if it has no owner yet."""
    existing = _find_by_client_request_id(supabase, client_request_id)
    if existing and user_id and not existing.get("reported_by_user_id"):
        supabase.table("assistance_requests").update({"reported_by_user_id": user_id}).eq("id", existing["id"]).execute()
        existing["reported_by_user_id"] = user_id
    return existing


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
    requested_at = raw.pop("requested_at", None)
    client_request_id = str(raw["client_request_id"]) if raw.get("client_request_id") else None
    raw["client_request_id"] = client_request_id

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

    # A request queued offline keeps the time it was made (MYR), within reason:
    # never in the future, never older than OFFLINE_MAX_AGE.
    if requested_at is not None:
        now = get_myr_now()
        if requested_at.tzinfo is None:
            requested_at = requested_at.replace(tzinfo=now.tzinfo)
        if now - OFFLINE_MAX_AGE <= requested_at <= now:
            data["created_at"] = requested_at.astimezone(now.tzinfo).isoformat()

    data.setdefault("request_type", "Rescue")
    data.setdefault("status", "Pending")
    data.setdefault("priority", _ASSIST_PRIORITY.get(data.get("request_type", "Rescue"), "High"))

    # Account linkage is optional, but only a verified token can establish it.
    user_id = (current_user or {}).get("id")
    if current_user and current_user.get("auth_source") == "dev_fallback":
        raise HTTPException(status_code=401, detail="A verified identity is required")
    data.pop("reporter_user_id", None)
    data["reported_by_user_id"] = user_id

    if client_request_id:
        try:
            existing = _existing_request(supabase, client_request_id, user_id)
        except Exception as e:
            logger.error(f"Supabase assistance lookup error: {e}")
            raise HTTPException(status_code=503, detail="SOS requests are temporarily unavailable")
        if existing:
            return existing

    if not data.get("display_id"):
        try:
            curr_year = get_myr_now().year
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
            data["display_id"] = f"SOS-{get_myr_now().year}-{uuid.uuid4().hex[:4].upper()}"

    try:
        res = supabase.table("assistance_requests").insert(data).execute()
        if not res.data:
            raise HTTPException(status_code=500, detail="Failed to create assistance request")
        created = cast(Dict[str, Any], {**data, **res.data[0]})
        _alert_new_sos(created)
        return created
    except HTTPException:
        raise
    except Exception as e:
        # Another route may have delivered this same SOS a moment ago.
        if client_request_id:
            try:
                existing = _existing_request(supabase, client_request_id, user_id)
            except Exception:
                existing = None
            if existing:
                return existing
        logger.error(f"Supabase assistance create error: {e}")
        raise HTTPException(status_code=503, detail="SOS requests are temporarily unavailable")


def _alert_new_sos(sos: Dict[str, Any]) -> None:
    """Tell the officers who dispatch squads that a citizen asked for help."""
    from app.services.notification import officer_alerts

    people = sos.get("people_affected") or 1
    officer_alerts.notify_officers(
        "DISPATCH_SQUADS",
        title=f"{sos.get('display_id') or 'New SOS'}: {sos.get('request_type') or 'Rescue'} request",
        message=f"{people} {'person' if people == 1 else 'people'} at {sos.get('location') or 'a shared location'} need help. Acknowledge it in Rescue Operations.",
        type_=officer_alerts.level_type(sos.get("priority") or "High"),
        category="Mission",
        link=officer_alerts.LINK_RESCUE,
    )


def _has_team_on_scene(supabase: Any, incident_id: str) -> bool:
    """Whether a live mission with a committed team is working this incident."""
    missions = (supabase.table("missions").select("id").eq("incident_id", incident_id)
                .in_("status", ["Pending", "In Progress"]).execute()).data or []
    if not missions:
        return False
    teams = (supabase.table("mission_assignments").select("id").in_("mission_id", [m["id"] for m in missions])
             .in_("status", ["Assigned", "Accepted", "En Route", "On Scene"]).limit(1).execute()).data
    return bool(teams)


def _apply_sos_update(supabase: Any, row_id: Any, old_status: str, update: Dict[str, Any]) -> Any:
    try:
        return supabase.table("assistance_requests").update(update).eq("id", row_id).eq("status", old_status).execute()
    except Exception as exc:
        if "closure_reason" not in str(exc):
            raise
        # The migration adding this column has not been applied yet: never block closing an SOS.
        logger.warning("assistance_requests.closure_reason is missing; run 20261110_sos_closure_reason.sql")
        kept = {k: v for k, v in update.items() if k != "closure_reason"}
        return supabase.table("assistance_requests").update(kept).eq("id", row_id).eq("status", old_status).execute()


def update_assistance_status(
    request_id: str,
    new_status: str,
    linked_incident_id: Optional[str] = None,
    current_user: Optional[Dict[str, Any]] = None,
    closure_reason: Optional[str] = None,
) -> Dict[str, Any]:
    """Enforce ownership and compare-and-set the SOS lifecycle without altering missions."""
    actor, officer = _sos_actor(current_user)
    valid = {"Pending", "Acknowledged", "Dispatched", "Resolved", "Cancelled"}
    if new_status not in valid:
        raise HTTPException(status_code=422, detail="Invalid SOS status")
    if linked_incident_id and not officer:
        raise HTTPException(status_code=403, detail="Only an officer can link an incident")
    try:
        uuid.UUID(request_id)
        column, value = "id", request_id
    except ValueError:
        column, value = "display_id", request_id.upper()
    supabase = require_supabase()
    try:
        query = supabase.table("assistance_requests").select("*").eq(column, value)
        if not officer:
            query = query.eq("reported_by_user_id", actor["id"])
        rows = query.limit(1).execute().data or []
        if not rows:
            raise HTTPException(status_code=404, detail="Assistance request not found")
        row: Dict[str, Any] = rows[0]
        old_status = row["status"]
        if old_status == new_status:
            return row
        if old_status in {"Resolved", "Cancelled"}:
            raise HTTPException(status_code=409, detail="This SOS is closed; submit a new request if help is needed again")
        if not officer and (new_status != "Cancelled" or old_status == "Dispatched"):
            raise HTTPException(status_code=403, detail="Only an officer can make this status change")
        transitions = {
            "Pending": {"Acknowledged", "Resolved", "Cancelled"},
            "Acknowledged": {"Dispatched", "Resolved", "Cancelled"},
            "Dispatched": {"Resolved", "Cancelled"},
        }
        if new_status not in transitions.get(old_status, set()):
            raise HTTPException(status_code=409, detail=f"Cannot change {old_status} to {new_status}")
        # Closing without a team being sent must say why (a Dispatched SOS that ends normally need not).
        if officer and not closure_reason and (
            new_status == "Cancelled" or (new_status == "Resolved" and old_status != "Dispatched")
        ):
            raise HTTPException(status_code=422, detail="Choose a reason for closing this SOS")
        if new_status == "Dispatched" and linked_incident_id and not _has_team_on_scene(supabase, linked_incident_id):
            raise HTTPException(status_code=409, detail="That incident has no active team; deploy a squad instead")
        update: Dict[str, Any] = {"status": new_status, "updated_at": get_myr_now_iso()}
        if officer:
            update["handled_by_user_id"] = actor["id"]
            if closure_reason and new_status in ("Resolved", "Cancelled"):
                update["closure_reason"] = closure_reason
        if linked_incident_id:
            update["linked_incident_id"] = linked_incident_id
        result = _apply_sos_update(supabase, row["id"], old_status, update)
        if not result.data:
            raise HTTPException(status_code=409, detail="This SOS changed while you were working; refresh and try again")
        if new_status == "Dispatched" and linked_incident_id:
            try:
                supabase.table("incident_logs").insert({
                    "incident_id": linked_incident_id,
                    "actor_user_id": actor["id"],
                    "actor_name_snapshot": actor.get("name") or "EOC Officer",
                    "actor_role_snapshot": actor.get("role"),
                    "action": "SOS Linked",
                    "detail": f"{row.get('display_id')} ({row.get('people_affected') or 1} people) linked to this response",
                    "logged_at": get_myr_now_iso(),
                }).execute()
            except Exception as log_err:  # noqa: BLE001 — the SOS is already linked
                logger.warning(f"SOS link log error: {log_err}")
        return {**row, **result.data[0]}
    except HTTPException:
        raise
    except Exception:
        logger.exception("SOS status update failed")
        raise HTTPException(status_code=503, detail="SOS requests are temporarily unavailable")
