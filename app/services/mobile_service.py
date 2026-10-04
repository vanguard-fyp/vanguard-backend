"""Service functions backing the mobile-specific endpoints.

Covers AI-recommended evacuation routes surfaced on the disaster map and
citizen emergency assistance (Rescue / Medical) requests.
"""

from app.core import database
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, cast
from fastapi import HTTPException

from app.models.incident import AssistanceRequestCreate
from app.services.base import require_supabase, prepare_for_insert
from app.core.logger import logger


# ─── Evacuation Routes ─────────────────────────────────────────────────────

def _normalise_points(raw: Any) -> List[Dict[str, float]]:
    """Coerce a stored `points` value (JSONB list or JSON string) into a list
    of {lat,lng} dicts the response model can validate."""
    import json

    value = raw
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except Exception:
            return []
    points: List[Dict[str, float]] = []
    if isinstance(value, list):
        for p in value:
            if isinstance(p, dict) and p.get("lat") is not None and p.get("lng") is not None:
                try:
                    points.append({"lat": float(p["lat"]), "lng": float(p["lng"])})
                except (TypeError, ValueError):
                    continue
    return points


def list_evacuation_routes(
    lat: Optional[float] = None,
    lng: Optional[float] = None,
) -> List[Dict[str, Any]]:
    """Return active AI-recommended evacuation routes.

    When an origin (`lat`/`lng`) is supplied the routes are ordered by proximity
    of their first vertex to that origin so the nearest options surface first.
    """
    supabase = require_supabase()
    try:
        res = (
            supabase.table("evacuation_routes")
            .select("*")
            .eq("is_active", True)
            .order("generated_at", desc=True)
            .execute()
        )
    except Exception as e:
        logger.error(f"Supabase evacuation route list error: {e}")
        raise HTTPException(status_code=500, detail=str(e))

    routes: List[Dict[str, Any]] = []
    for row in (res.data or []):
        if not isinstance(row, dict):
            continue
        item = dict(row)
        item["points"] = _normalise_points(row.get("points"))
        routes.append(item)

    if lat is not None and lng is not None:
        def _origin_distance(route: Dict[str, Any]) -> float:
            pts = route.get("points") or []
            if not pts:
                return float("inf")
            first = pts[0]
            return (float(first["lat"]) - lat) ** 2 + (float(first["lng"]) - lng) ** 2

        routes.sort(key=_origin_distance)

    return routes


# ─── Affected Disaster Areas (Polygons & Perimeters) ───────────────────────

def list_affected_areas() -> List[Dict[str, Any]]:
    """Return active disaster impact perimeters and evacuation hazard zones."""
    supabase = require_supabase()
    try:
        inc_res = (
            supabase.table("incidents")
            .select("*")
            .not_.is_("lat", "null")
            .not_.is_("lng", "null")
            .execute()
        )
        areas: List[Dict[str, Any]] = []
        for inc in (inc_res.data or []):
            status = (inc.get("status") or "").lower().strip()
            if status in ("resolved", "archived", "rejected", "closed"):
                continue
            lat = inc.get("lat")
            lng = inc.get("lng")
            if lat is None or lng is None:
                continue
            sev = (inc.get("severity") or "Medium").capitalize()
            radius = 2000.0 if sev == "Critical" else (1200.0 if sev == "High" else (800.0 if sev == "Medium" else 500.0))
            areas.append({
                "id": f"area-{inc.get('id')}",
                "name": f"{inc.get('title', 'Disaster Zone')} Impact Zone",
                "disaster_type": inc.get("type", "Disaster"),
                "severity": sev,
                "center_lat": float(lat),
                "center_lng": float(lng),
                "radius_meters": radius,
                "description": inc.get("description") or "Active incident area with response activity.",
                "affected_population": inc.get("affected_population") or 500,
            })
        return areas
    except Exception as e:
        logger.warning(f"list_affected_areas synthesis error: {e}")
        return []


# ─── Assistance Requests (citizen Rescue / Medical) ────────────────────────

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
        # Flatten the joined disaster_types object → disaster_type string.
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
    # prepare_for_insert → strip_virtual_fields removes "coordinates" (it is
    # listed as a virtual field since incidents use lat/lng columns directly).
    raw = payload.model_dump()
    coords = raw.pop("coordinates", None)          # (lat, lng) tuple or None
    disaster_type_name: Optional[str] = raw.pop("disaster_type", None)

    data = prepare_for_insert(raw)

    # Ensure media_urls is preserved as a list of strings
    media_raw = raw.get("media_urls")

    if isinstance(media_raw, str):
        media: List[str] = [media_raw] if media_raw else []
    elif isinstance(media_raw, list):
        media = [str(url) for url in media_raw if url]
    else:
        media = []

    data["media_urls"] = media

    # Flatten coordinates → lat / lng columns.
    if coords:
        data["lat"] = coords[0]
        data["lng"] = coords[1]
    else:
        # Fall back to flat lat/lng that may have survived on the raw payload.
        data.setdefault("lat", raw.get("lat", 3.0738))
        data.setdefault("lng", raw.get("lng", 101.5183))

    # The Pydantic model carries `disaster_type` (a human-readable name such
    # as 'Flood'), but the DB column is `disaster_type_id UUID FK → disaster_types`.
    # Resolve the name to a UUID and swap the key before inserting.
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

    # Resolve the row by id then display_id.
    row = None
    try:
        res = supabase.table("assistance_requests").select("*").eq("id", request_id).limit(1).execute()
        if res.data:
            row = res.data[0]
        else:
            res2 = supabase.table("assistance_requests").select("*").ilike("display_id", request_id).limit(1).execute()
            if res2.data:
                row = res2.data[0]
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


# ─── Nearby public emergency facilities (reads map_pois) ───────────────────

def list_nearby_facilities(
    lat: Optional[float] = None,
    lng: Optional[float] = None,
    query: Optional[str] = None,
    limit: int = 20,
) -> List[Dict[str, Any]]:
    """Return public emergency facilities (Hospital / Shelter) from map_pois,
    optionally ranked by proximity to the citizen or filtered by a text query.
    """
    supabase = require_supabase()
    try:
        q = supabase.table("map_pois").select("*").in_("category", ["Hospital", "Shelter"])
        res = q.execute()
    except Exception as e:
        logger.error(f"Nearby facilities error: {e}")
        raise HTTPException(status_code=500, detail=str(e))

    rows = [r for r in (res.data or []) if isinstance(r, dict)]

    if query:
        ql = query.lower()
        rows = [r for r in rows if ql in str(r.get("name", "")).lower() or ql in str(r.get("details", "")).lower()]

    from math import radians, sin, cos, asin, sqrt

    def _dist_km(r: Dict[str, Any]) -> float:
        if lat is None or lng is None or r.get("lat") is None or r.get("lng") is None:
            return float("inf")
        earth = 6371.0
        d_lat = radians(float(r["lat"]) - lat)
        d_lng = radians(float(r["lng"]) - lng)
        a = sin(d_lat / 2) ** 2 + cos(radians(lat)) * cos(radians(float(r["lat"]))) * sin(d_lng / 2) ** 2
        return 2 * earth * asin(sqrt(a))

    if lat is not None and lng is not None:
        for r in rows:
            r["distance_km"] = round(_dist_km(r), 2)
        rows.sort(key=lambda r: r.get("distance_km", float("inf")))

    return rows[: max(1, limit)]


# ─── FCM device token registration ────────────────────────────────────────

def register_device_token(
    token: str,
    platform: str = "android",
    user_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Upsert an FCM device token so the push fan-out can target this device."""
    supabase = require_supabase()
    if not token:
        raise HTTPException(status_code=422, detail="token is required")
    payload = {
        "token": token,
        "platform": platform if platform in ("android", "ios", "web") else "android",
        "user_id": user_id,
        "is_active": True,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    try:
        res = supabase.table("device_tokens").upsert(payload, on_conflict="token").execute()
        return cast(Dict[str, Any], (res.data or [payload])[0])
    except Exception as e:
        logger.error(f"Device token register error: {e}")
        raise HTTPException(status_code=500, detail=str(e))
