import re
from datetime import datetime, timezone, timedelta
from typing import Any, Dict, List, Optional, Set, cast
from fastapi import HTTPException, status

from app.models.incident import IncidentCreate, IncidentUpdate, MapPOICreate, MapPOIUpdate
from app.services.base import require_supabase, prepare_for_insert, prepare_for_update
from app.core.cache import clear_cache
from app.core.logger import logger

# In-process cache: disaster type name → UUID, populated on first use.
_disaster_type_cache: Dict[str, str] = {}


def _resolve_disaster_type_id(supabase: Any, type_name: Optional[str]) -> Optional[str]:
    """Resolve a disaster type name (e.g. 'Flood') to its disaster_types.id UUID.

    Results are cached for the lifetime of the process — the disaster_types table
    is small and static, so a full re-fetch is acceptable on a cold start or miss.
    Returns None if type_name is blank (caller must handle the NOT NULL constraint).
    """
    if not type_name:
        return None
    if type_name in _disaster_type_cache:
        return _disaster_type_cache[type_name]
    try:
        res = supabase.table("disaster_types").select("id, name").execute()
        for row in (res.data or []):
            name = row.get("name") or ""
            uid = row.get("id") or ""
            if name and uid:
                _disaster_type_cache[name] = uid
        if type_name in _disaster_type_cache:
            return _disaster_type_cache[type_name]
        # Fuzzy fallback: partial case-insensitive match
        type_lower = type_name.lower()
        for name, uid in _disaster_type_cache.items():
            if type_lower in name.lower() or name.lower() in type_lower:
                logger.warning(f"Disaster type '{type_name}' not found exactly; using fuzzy match '{name}'.")
                return uid
    except Exception as e:
        logger.warning(f"disaster_types lookup failed: {e}")
    return None


def _insert_with_schema_fallback(supabase: Any, table_name: str, payload: Dict[str, Any]) -> Any:
    """Insert row with automatic column fallback if remote Supabase schema is missing newly added columns."""
    current_payload = dict(payload)
    for _ in range(6):
        try:
            return supabase.table(table_name).insert(current_payload).execute()
        except Exception as e:
            err_str = str(e)
            match = re.search(r"Could not find the '([^']+)' column", err_str)
            if match:
                missing_col = match.group(1)
                if missing_col in current_payload:
                    logger.warning(f"Remote Supabase table '{table_name}' lacks column '{missing_col}'. Retrying insert without it.")
                    del current_payload[missing_col]
                    continue
            raise e
    return supabase.table(table_name).insert(current_payload).execute()


def _update_with_schema_fallback(supabase: Any, table_name: str, payload: Dict[str, Any], record_id: str) -> Any:
    """Update row with automatic column fallback if remote Supabase schema is missing newly added columns."""
    current_payload = dict(payload)
    for _ in range(6):
        try:
            return supabase.table(table_name).update(current_payload).eq("id", record_id).execute()
        except Exception as e:
            err_str = str(e)
            match = re.search(r"Could not find the '([^']+)' column", err_str)
            if match:
                missing_col = match.group(1)
                if missing_col in current_payload:
                    logger.warning(f"Remote Supabase table '{table_name}' lacks column '{missing_col}'. Retrying update without it.")
                    del current_payload[missing_col]
                    continue
            raise e
    return supabase.table(table_name).update(current_payload).eq("id", record_id).execute()


# ─── Incident Audit Logging ───────────────────────────────────────────────────

def _lookup_user_metadata(supabase: Any, user_id_or_name: Optional[str]) -> Dict[str, Optional[str]]:
    """Lookup canonical user details from users table if available."""
    if not user_id_or_name:
        return {"user_id": None, "name": "System", "role": "System / Sensor Bot", "agency": "NADMA"}
    try:
        # Try ID match
        res = supabase.table("users").select("id, name, role, agency").eq("id", user_id_or_name).limit(1).execute()
        if res.data and len(res.data) > 0:
            u = res.data[0]
            return {"user_id": u.get("id"), "name": u.get("name"), "role": u.get("role"), "agency": u.get("agency")}
        # Try name match
        res_name = supabase.table("users").select("id, name, role, agency").ilike("name", f"%{user_id_or_name}%").limit(1).execute()
        if res_name.data and len(res_name.data) > 0:
            u = res_name.data[0]
            return {"user_id": u.get("id"), "name": u.get("name"), "role": u.get("role"), "agency": u.get("agency")}
    except Exception as e:
        logger.debug(f"User lookup skipped/failed: {e}")
    return {"user_id": None, "name": user_id_or_name, "role": "Officer", "agency": "NADMA"}


def _write_incident_log(
    supabase: Any,
    incident_id: str,
    actor: str,
    action: str,
    detail: Optional[str] = None,
    actor_user_id: Optional[str] = None,
    actor_role: Optional[str] = None,
    actor_agency: Optional[str] = None,
) -> None:
    """Insert a single audit log entry for an incident, linking actor to users table. Fire-and-forget."""
    try:
        meta = _lookup_user_metadata(supabase, actor_user_id or actor)
        log_payload = {
            "incident_id": incident_id,
            # Schema-correct column names (actor_name_snapshot, actor_role_snapshot, actor_agency_snapshot)
            "actor_name_snapshot": meta.get("name") or actor,
            "actor_role_snapshot": actor_role or meta.get("role"),
            "actor_agency_snapshot": actor_agency or meta.get("agency"),
            "action": action,
            "detail": detail,
            "actor_user_id": meta.get("user_id") or actor_user_id,
            "logged_at": datetime.now(timezone.utc).isoformat(),
        }
        _insert_with_schema_fallback(supabase, "incident_logs", log_payload)
    except Exception as log_err:
        logger.warning(f"Incident log write failed for {incident_id}: {log_err}")


def _find_incident_row(supabase: Any, incident_id: str) -> Optional[Dict[str, Any]]:
    """Helper to locate an incident row by exact UUID, display_id (e.g. INC-2026-001), or prefix."""
    clean = incident_id.strip()

    _sel = "*, disaster_types(name)"

    # 1. Exact match on id
    res = supabase.table("incidents").select(_sel).eq("id", clean).execute()
    if res.data and len(res.data) > 0:
        return cast(Dict[str, Any], res.data[0])

    # 2. Exact case-insensitive match on display_id (INC-2026-001)
    res_disp = supabase.table("incidents").select(_sel).eq("display_id", clean).execute()
    if res_disp.data and len(res_disp.data) > 0:
        return cast(Dict[str, Any], res_disp.data[0])

    # 2b. Case-insensitive fallback (handles lowercase input)
    res_disp_ci = supabase.table("incidents").select(_sel).ilike("display_id", clean).execute()
    if res_disp_ci.data and len(res_disp_ci.data) > 0:
        return cast(Dict[str, Any], res_disp_ci.data[0])

    # 3. Case-insensitive prefix / partial match on id
    res2 = supabase.table("incidents").select(_sel).ilike("id", f"%{clean}%").execute()
    if res2.data and len(res2.data) > 0:
        return cast(Dict[str, Any], res2.data[0])

    return None


def enrich_incident(incident: Dict[str, Any]) -> Dict[str, Any]:
    """Normalize an incident record and add sensor-trigger presentation data."""
    inc = dict(incident)
    # Normalize disaster_type FK join → flat `type` field expected by the rest of the code
    if "type" not in inc or inc.get("type") is None:
        dt = inc.pop("disaster_types", None)
        if isinstance(dt, dict):
            inc["type"] = dt.get("name")
        elif isinstance(dt, str):
            inc["type"] = dt
    else:
        inc.pop("disaster_types", None)  # clean up the nested key if type already present
    inc_type = inc.get("type", "Flood")
    severity = inc.get("severity", "Medium")
    # Support both new occurred_at column name and legacy timestamp column name
    timestamp = inc.get("occurred_at") or inc.get("timestamp", "")
    district = inc.get("district", "District")
    inc_id = inc.get("id", "INC-001")

    # 1. Metrology Trigger Alert (computed only for sensor / hydrological / telemetry sources)
    source_type = inc.get("source_type") or inc.get("sourceType", "")
    source_name = str(inc.get("source", "")).lower()
    is_sensor_source = (
        source_type == "Metrological / Sensor"
        or any(k in source_name for k in ("sensor", "hydrological", "telemetry", "radar", "iot", "jps"))
    ) and not any(k in source_name for k in ("citizen", "sos", "999"))

    if is_sensor_source and "trigger_alert" not in inc:
        base_val = 92 if severity == "Critical" else (78 if severity == "High" else (60 if severity == "Medium" else 40))
        metric_map = {
            "Flood": ("Hydrological Monitor", "RiverLevel", "m"),
            "Flash Flood": ("Hydrological Monitor", "RiverLevel", "m"),
            "Landslide": ("Seismic Sensor", "SoilMoisture", "%"),
            "Forest Fire": ("Metrology Station", "WindSpeed", "km/h"),
            "Severe Storm": ("Metrology Station", "Rainfall", "mm"),
        }
        source, metric, unit = metric_map.get(inc_type, ("Metrology Station", "Rainfall", "mm"))
        inc["trigger_alert"] = {
            "id": f"TRG-{inc_id}",
            "source": source,
            "readings": [
                {
                    "metric": metric,
                    "value": f"{base_val - 4}.2",
                    "unit": unit,
                    "threshold": f"{base_val - 8}.0",
                    "status": "Warning",
                    "timestamp": "T-1h",
                },
                {
                    "metric": metric,
                    "value": f"{base_val}.8",
                    "unit": unit,
                    "threshold": f"{base_val - 8}.0",
                    "status": "Breached",
                    "timestamp": "Current",
                },
            ],
            "severity": severity,
            "district": district,
            "status": "Active Trigger",
            "confidence_score": 88 if severity == "Critical" else (75 if severity == "High" else 62),
            "suggested_disaster_level": inc.get("disaster_level", "Level 2: State"),
            "prediction_window": "Next 6-12 hours",
        }

    return inc


def _normalize_incident_log(log_row: Dict[str, Any]) -> Dict[str, Any]:
    """Map persisted incident_logs columns to the public API contract."""
    log = dict(log_row)
    log["actor"] = log.get("actor") or log.get("actor_name_snapshot") or "System"
    log["actor_role"] = log.get("actor_role") or log.get("actor_role_snapshot")
    log["actor_agency"] = log.get("actor_agency") or log.get("actor_agency_snapshot")
    return log


def _enrich_incident_collection(
    supabase: Any, incidents: List[Dict[str, Any]]
) -> List[Dict[str, Any]]:
    """Attach persisted verifier identities and impact history to incident rows."""
    if not incidents:
        return []

    incident_ids = [str(incident["id"]) for incident in incidents if incident.get("id")]
    verifier_ids = sorted({
        str(incident["verified_by_user_id"])
        for incident in incidents
        if incident.get("verified_by_user_id")
    })
    users_by_id: Dict[str, Dict[str, Any]] = {}
    if verifier_ids:
        try:
            user_res = (
                supabase.table("users")
                .select("id, name, role, agency")
                .in_("id", verifier_ids)
                .execute()
            )
            users_by_id = {str(user["id"]): user for user in (user_res.data or [])}
        except Exception as e:
            logger.warning(f"Could not resolve incident verification officers: {e}")

    snapshots_by_incident: Dict[str, List[Dict[str, Any]]] = {incident_id: [] for incident_id in incident_ids}
    if incident_ids:
        try:
            snapshot_res = (
                supabase.table("incident_impact_snapshots")
                .select("incident_id, affected_population, casualties_count, recorded_at")
                .in_("incident_id", incident_ids)
                .order("recorded_at")
                .execute()
            )
            for snapshot in snapshot_res.data or []:
                incident_id = str(snapshot.get("incident_id"))
                snapshots_by_incident.setdefault(incident_id, []).append(snapshot)
        except Exception as e:
            logger.warning(f"Could not load incident impact snapshots: {e}")

    enriched_incidents: List[Dict[str, Any]] = []
    for raw_incident in incidents:
        incident = enrich_incident(raw_incident)
        verifier = users_by_id.get(str(incident.get("verified_by_user_id")))
        if verifier:
            incident["verified_by"] = verifier.get("name")
            incident["verified_by_role"] = verifier.get("role")
            incident["verified_by_agency"] = verifier.get("agency")

        timeline: List[Dict[str, Any]] = []
        for snapshot in snapshots_by_incident.get(str(incident.get("id")), []):
            timeline.append({
                "timestamp": snapshot.get("recorded_at"),
                "affected_population": snapshot.get("affected_population", 0),
                "casualties_count": snapshot.get("casualties_count", 0),
                "severity": incident.get("severity"),
                "impact_radius_km": None,
                "note": "Persisted impact assessment snapshot",
                "is_predicted": False,
                "stage": "Recorded assessment",
            })
        incident["impact_timeline"] = timeline
        enriched_incidents.append(incident)
    return enriched_incidents


# ─── Incidents ────────────────────────────────────────────────────────────────

def list_incidents(
    severity: Optional[str] = None,
    status_filter: Optional[str] = None,
    district: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Retrieve all disaster incident reports with optional query filters."""
    supabase = require_supabase()
    try:
        query = supabase.table("incidents").select("*, disaster_types(name)").order("occurred_at", desc=True)
        if severity:
            query = query.eq("severity", severity)
        if status_filter:
            query = query.eq("status", status_filter)
        else:
            query = query.neq("status", "Archived")
        if district:
            query = query.ilike("district", f"%{district}%")
        res = query.execute()
        rows = [item for item in (res.data or []) if isinstance(item, dict)]
        return _enrich_incident_collection(supabase, rows)
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Supabase incident list error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


def get_incident_by_id(incident_id: str) -> Dict[str, Any]:
    """Retrieve single incident details by ID, including operational action log."""
    supabase = require_supabase()
    try:
        row = _find_incident_row(supabase, incident_id)
        if not row:
            raise HTTPException(status_code=404, detail=f"Incident {incident_id} not found")

        real_id = row["id"]
        enriched = _enrich_incident_collection(supabase, [row])[0]
        # Fetch audit logs for this incident
        try:
            log_res = (
                supabase.table("incident_logs")
                .select("*")
                .eq("incident_id", real_id)
                .order("logged_at", desc=True)
                .execute()
            )
            action_log: List[Dict[str, Any]] = []
            for log_row in (log_res.data or []):
                action_log.append(_normalize_incident_log(log_row))
            enriched["action_log"] = action_log
        except Exception as log_err:
            logger.warning(f"Could not fetch incident logs for {real_id}: {log_err}")
            empty_action_log: List[Dict[str, Any]] = []
            enriched["action_log"] = empty_action_log

        return enriched
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Supabase incident get error: {e}")
        raise HTTPException(status_code=404, detail=f"Incident {incident_id} not found")


def get_incident_logs(incident_id: str) -> List[Dict[str, Any]]:
    """Fetch the operational audit log for a specific incident by UUID or display_id."""
    supabase = require_supabase()
    try:
        row = _find_incident_row(supabase, incident_id)
        if not row:
            raise HTTPException(status_code=404, detail=f"Incident {incident_id} not found")
        real_id = row["id"]
        log_res = (
            supabase.table("incident_logs")
            .select("*")
            .eq("incident_id", real_id)
            .order("logged_at", desc=True)
            .execute()
        )
        result: List[Dict[str, Any]] = []
        for log_row in (log_res.data or []):
            result.append(_normalize_incident_log(log_row))
        return result
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Supabase incident logs error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


# Duplicate-report detection window and radius for citizen submissions.
_DUP_WINDOW_HOURS = 6
_DUP_RADIUS_KM = 0.5


def _haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Great-circle distance in kilometres between two lat/lng points."""
    from math import radians, sin, cos, asin, sqrt

    r = 6371.0
    d_lat = radians(lat2 - lat1)
    d_lng = radians(lng2 - lng1)
    a = sin(d_lat / 2) ** 2 + cos(radians(lat1)) * cos(radians(lat2)) * sin(d_lng / 2) ** 2
    return 2 * r * asin(sqrt(a))


def _find_duplicate_incident(
    supabase: Any,
    data: Dict[str, Any],
    reporter_user_id: Optional[str],
    reporter_contact: Optional[str],
) -> Optional[Dict[str, Any]]:
    """Return an existing open incident that duplicates this citizen submission.

    A duplicate is an incident from the SAME reporter (matched by user id or
    contact), of the SAME disaster type, still open (not Resolved/Rejected/
    Archived), located within :data:`_DUP_RADIUS_KM` and reported within the
    last :data:`_DUP_WINDOW_HOURS`.
    """
    if not reporter_user_id and not reporter_contact:
        return None

    lat = data.get("lat")
    lng = data.get("lng")
    inc_type = data.get("type")

    try:
        query = (
            supabase.table("incidents")
            .select("id, display_id, disaster_types(name), lat, lng, occurred_at, created_at, status, reported_by_user_id, reporter_contact")
            .neq("status", "Resolved")
            .neq("status", "Rejected")
            .neq("status", "Archived")
        )
        # Prefer a precise reporter match server-side; fall back to contact.
        if reporter_user_id:
            query = query.eq("reported_by_user_id", reporter_user_id)
        elif reporter_contact:
            query = query.eq("reporter_contact", reporter_contact)
        res = query.execute()
    except Exception as e:
        logger.warning(f"Duplicate-incident lookup skipped: {e}")
        return None

    cutoff = datetime.now(timezone.utc) - timedelta(hours=_DUP_WINDOW_HOURS)
    for row in (res.data or []):
        if not isinstance(row, dict):
            continue
        if inc_type and row.get("type") and row.get("type") != inc_type:
            continue
        # Time window check (tolerate missing/naive timestamps).
        ts_raw = row.get("occurred_at") or row.get("created_at")
        if ts_raw:
            try:
                ts = datetime.fromisoformat(str(ts_raw).replace("Z", "+00:00"))
                if ts.tzinfo is None:
                    ts = ts.replace(tzinfo=timezone.utc)
                if ts < cutoff:
                    continue
            except Exception:
                pass
        # Proximity check.
        try:
            if lat is not None and lng is not None and row.get("lat") is not None and row.get("lng") is not None:
                dist = _haversine_km(float(lat), float(lng), float(row["lat"]), float(row["lng"]))
                if dist > _DUP_RADIUS_KM:
                    continue
        except Exception:
            pass
        return row
    return None


def create_incident(
    payload: IncidentCreate,
    current_user: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Create a new disaster incident report, linking reporter user ID and source type.

    Rejects a submission (HTTP 409) when it duplicates an existing open report
    from the same citizen, so a hazard is not reported twice.
    """
    supabase = require_supabase()
    try:
        # Extract fields that need special handling BEFORE prepare_for_insert strips them
        raw = payload.model_dump()
        raw_coords = raw.pop("coordinates", None)
        raw_type = raw.pop("type", None)

        data = prepare_for_insert(raw, id_prefix="INC")

        # Apply coordinates
        if raw_coords:
            data["lat"], data["lng"] = raw_coords[0], raw_coords[1]

        data["status"] = data.get("status") or "Unverified"
        data["occurred_at"] = data.get("occurred_at") or datetime.now(timezone.utc).isoformat()

        # Resolve type name → disaster_type_id UUID (new schema requirement)
        type_name = raw_type
        if not data.get("disaster_type_id"):
            dt_id = _resolve_disaster_type_id(supabase, type_name)
            if not dt_id:
                raise HTTPException(
                    status_code=422,
                    detail=f"Unknown disaster type '{type_name}'. Must match a name in the disaster_types table."
                )
            data["disaster_type_id"] = dt_id

        # ── Duplicate disaster report rejection ──────────────────────────────
        # Only guard citizen-originated reports; agency/sensor feeds may legitimately
        # file overlapping records.
        _source = str(data.get("source", "")).lower()
        _is_citizen = (
            (current_user or {}).get("role") == "Citizen Reporter"
            or "citizen" in _source
            or "sos" in _source
            or "999" in _source
        )
        if _is_citizen:
            dup_user_id = (current_user or {}).get("id") or data.get("reported_by_user_id")
            dup_contact = data.get("reporter_contact")
            existing = _find_duplicate_incident(supabase, data, dup_user_id, dup_contact)
            if existing:
                existing_ref = existing.get("display_id") or existing.get("id")
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail={
                        "code": "DUPLICATE_INCIDENT",
                        "message": "This disaster has already been reported.",
                        "existing_incident_id": existing.get("id"),
                        "existing_display_id": existing.get("display_id"),
                        "reference": existing_ref,
                    },
                )

        # Generate sequential display_id (e.g. INC-2026-001) if not provided
        if not data.get("display_id"):
            try:
                curr_year = datetime.now(timezone.utc).year
                prefix = f"INC-{curr_year}-"
                existing_res = supabase.table("incidents").select("display_id").ilike("display_id", f"{prefix}%").execute()
                max_num = 0
                for row in (existing_res.data or []):
                    d_id = row.get("display_id") or ""
                    if d_id.startswith(prefix):
                        num_part = d_id[len(prefix):]
                        if num_part.isdigit():
                            max_num = max(max_num, int(num_part))
                data["display_id"] = f"{prefix}{max_num + 1:03d}"
            except Exception:
                curr_year = datetime.now(timezone.utc).year
                import uuid
                data["display_id"] = f"INC-{curr_year}-{uuid.uuid4().hex[:4].upper()}"

        # Determine user identity
        user_id = (current_user or {}).get("id") or data.get("reported_by_user_id")
        user_name = (current_user or {}).get("name") or data.get("reporter_name") or data.get("source", "System")
        user_role = (current_user or {}).get("role")
        user_agency = (current_user or {}).get("agency")

        if user_id and not data.get("reported_by_user_id"):
            data["reported_by_user_id"] = user_id
        if user_name and not data.get("reporter_name"):
            data["reporter_name"] = user_name
        res = _insert_with_schema_fallback(supabase, "incidents", data)
        if not res.data:
            raise HTTPException(status_code=500, detail="Failed to create incident in database")
        clear_cache()
        # Re-fetch with disaster_types join so enrich_incident has the type name
        created_id = res.data[0]["id"]
        try:
            refetch = supabase.table("incidents").select("*, disaster_types(name)").eq("id", created_id).single().execute()
            merged_created = refetch.data if refetch.data else {**data, **res.data[0], "type": type_name}
        except Exception:
            # Fallback: stitch type_name back in manually so the response validates
            merged_created = {**data, **res.data[0], "type": type_name}
        created = enrich_incident(cast(Dict[str, Any], merged_created))
        _write_incident_log(
            supabase,
            incident_id=res.data[0]["id"],
            actor=user_name,
            action="Incident Created",
            detail=f"New {type_name or 'incident'} incident reported at {data.get('location', '')} (Source: {data.get('source', 'System')})",
            actor_user_id=user_id,
            actor_role=user_role,
            actor_agency=user_agency,
        )
        return get_incident_by_id(created_id)
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Supabase incident create error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


def resolve_incident(
    incident_id: str,
    outcome_notes: Optional[str] = None,
    resolver_name: Optional[str] = None,
    current_user: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Mark an incident as Resolved, synthesize operational outcomes, and release squads."""
    supabase = require_supabase()
    row = _find_incident_row(supabase, incident_id)
    if not row:
        raise HTTPException(status_code=404, detail=f"Incident {incident_id} not found")
    real_id = row["id"]

    resolver = resolver_name or (current_user or {}).get("name") or "EOC Incident Commander"
    resolver_id = (current_user or {}).get("id")
    resolver_role = (current_user or {}).get("role") or "Disaster Management Officer"
    resolver_agency = (current_user or {}).get("agency") or "NADMA"
    notes = outcome_notes or "Disaster containment achieved. Search and rescue operations completed."
    
    try:
        now_iso = datetime.now(timezone.utc).isoformat()
        # 1. Update incident status to Resolved and record resolution end date
        update_data: Dict[str, Any] = {
            "status": "Resolved",
            "resolved_at": now_iso,
        }
        if resolver_id:
            update_data["resolved_by_user_id"] = resolver_id
        if outcome_notes:
            update_data["outcome_notes"] = notes

        res = _update_with_schema_fallback(supabase, "incidents", update_data, real_id)

        if not res.data:
            raise HTTPException(status_code=404, detail=f"Incident {incident_id} not found")

        # 2. Release assigned teams to Available (new schema uses mission_assignments, no direct FK)
        try:
            # Find teams assigned to this incident via mission_assignments → missions
            mission_res = supabase.table("missions").select("id").eq("incident_id", real_id).execute()
            mission_ids = [m["id"] for m in (mission_res.data or [])]
            if mission_ids:
                asgn_res = supabase.table("mission_assignments").select("team_id").in_("mission_id", mission_ids).execute()
                team_ids = list({a["team_id"] for a in (asgn_res.data or []) if a.get("team_id")})
                if team_ids:
                    supabase.table("rescue_teams").update({
                        "status": "Available",
                    }).in_("id", team_ids).execute()
        except Exception as team_err:
            logger.debug(f"Rescue teams release skipped: {team_err}")

        # 3. Mark in-progress missions as Completed
        try:
            supabase.table("missions").update({
                "status": "Completed",
            }).eq("incident_id", real_id).eq("status", "In Progress").execute()
        except Exception as miss_err:
            logger.debug(f"Missions completion update skipped: {miss_err}")

        # 4. Write audit log
        _write_incident_log(
            supabase,
            incident_id=real_id,
            actor=resolver,
            action="Incident Resolved",
            detail=f"Outcome: {notes}",
            actor_user_id=resolver_id,
            actor_role=resolver_role,
            actor_agency=resolver_agency,
        )

        clear_cache()
        return get_incident_by_id(real_id)
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Supabase incident resolve error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


def update_incident(
    incident_id: str,
    payload: IncidentUpdate,
    current_user: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Update details, severity, or verification status of an incident."""
    supabase = require_supabase()
    row = _find_incident_row(supabase, incident_id)
    if not row:
        raise HTTPException(status_code=404, detail=f"Incident {incident_id} not found")
    real_id = row["id"]

    actor_id = (current_user or {}).get("id")
    actor_name = (current_user or {}).get("name") or "EOC Officer"
    actor_role = (current_user or {}).get("role")
    actor_agency = (current_user or {}).get("agency")

    # Extract fields that need special handling BEFORE prepare_for_update strips them
    raw = payload.model_dump()
    # coordinates must be split to lat/lng; extract before strip_virtual_fields removes it
    raw_coords = raw.pop("coordinates", None)
    # type must be resolved to disaster_type_id; extract before strip_virtual_fields removes it
    raw_type = raw.pop("type", None)

    # Sanitize payload: strip display_id, convert camelCase to snake_case, strip virtual fields
    data = prepare_for_update(raw)

    # Apply coordinates if provided
    if raw_coords:
        data["lat"], data["lng"] = raw_coords[0], raw_coords[1]

    # Resolve type name → disaster_type_id UUID if caller sent a type change
    if raw_type and not data.get("disaster_type_id"):
        dt_id = _resolve_disaster_type_id(supabase, raw_type)
        if dt_id:
            data["disaster_type_id"] = dt_id
        else:
            logger.warning(f"update_incident: unknown disaster type '{raw_type}' — skipping type update.")

    # Automatically record verified_at and verified_by_user_id when verifying
    if data.get("status") == "Verified":
        if not data.get("verified_at"):
            data["verified_at"] = datetime.now(timezone.utc).isoformat()
        if not data.get("verified_by_user_id") and actor_id:
            data["verified_by_user_id"] = actor_id

    if data.get("status") == "Rejected":
        rejection_reason = str(data.get("rejection_reason") or "").strip()
        if not rejection_reason:
            raise HTTPException(status_code=422, detail="rejection_reason is required when rejecting an incident")
        data["rejection_reason"] = rejection_reason
        if not data.get("verified_by_user_id") and actor_id:
            data["verified_by_user_id"] = actor_id

    # Automatically record resolved_at when resolving or closing
    if data.get("status") in ("Resolved", "Closed"):
        if not data.get("resolved_at"):
            data["resolved_at"] = datetime.now(timezone.utc).isoformat()
        if not data.get("resolved_by_user_id") and actor_id:
            data["resolved_by_user_id"] = actor_id

    if not data:
        # Nothing to update
        return enrich_incident(row)

    try:
        res = _update_with_schema_fallback(supabase, "incidents", data, real_id)
        if not res.data:
            raise HTTPException(status_code=404, detail=f"Incident {incident_id} not found")
        clear_cache()
        # Build a human-readable log detail
        changes = ", ".join(
            f"{k} → {v}" for k, v in data.items()
            if k not in ("verified_by_user_id", "resolved_by_user_id", "updated_at")
        )
        # Use the most specific action for known status transitions
        if data.get("status") == "Verified":
            log_action = "Incident Verified"
        elif data.get("status") == "Rejected":
            log_action = "Incident Rejected"
        elif data.get("severity"):
            log_action = "Severity Changed"
        else:
            log_action = "Incident Updated"
        _write_incident_log(
            supabase,
            incident_id=real_id,
            actor=actor_name,
            action=log_action,
            detail=changes or "Record updated",
            actor_user_id=actor_id,
            actor_role=actor_role,
            actor_agency=actor_agency,
        )
        return get_incident_by_id(real_id)
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Supabase incident update error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


def delete_incident(incident_id: str) -> None:
    """Soft delete / Archive an incident report."""
    supabase = require_supabase()
    row = _find_incident_row(supabase, incident_id)
    if not row:
        raise HTTPException(status_code=404, detail=f"Incident {incident_id} not found")
    real_id = row["id"]
    try:
        supabase.table("incidents").update({"status": "Archived"}).eq("id", real_id).execute()
        clear_cache()
        logger.info(f"Archived incident {incident_id} ({real_id})")
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Supabase incident archive error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


# ─── Points of Interest (POIs) ────────────────────────────────────────────────

def list_map_pois() -> List[Dict[str, Any]]:
    """Retrieve GIS Map Points of Interest."""
    supabase = require_supabase()
    try:
        res = supabase.table("map_pois").select("*").order("name").execute()
        return cast(List[Dict[str, Any]], res.data or [])
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Supabase POI list error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


def create_map_poi(payload: MapPOICreate) -> Dict[str, Any]:
    """Register a new Map Point of Interest."""
    supabase = require_supabase()
    data = payload.model_dump(by_alias=True)
    coords = data.pop("coordinates", None)
    if coords:
        data["lat"], data["lng"] = coords[0], coords[1]
    capacity = data.pop("capacity", None)
    if capacity:
        data["capacity_current"] = capacity.get("current")
        data["capacity_max"] = capacity.get("max")

    try:
        res = supabase.table("map_pois").insert(data).execute()
        if not res.data:
            raise HTTPException(status_code=500, detail="Failed to create POI in database")
        return cast(Dict[str, Any], res.data[0])
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Supabase POI create error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


def update_map_poi(poi_id: str, payload: MapPOIUpdate) -> Dict[str, Any]:
    """Update details, status, or capacity of a Map Point of Interest."""
    supabase = require_supabase()
    data = {k: v for k, v in payload.model_dump(by_alias=True).items() if v is not None}
    coords = data.pop("coordinates", None)
    if coords:
        data["lat"], data["lng"] = coords[0], coords[1]
    capacity = data.pop("capacity", None)
    if capacity:
        data["capacity_current"] = capacity.get("current")
        data["capacity_max"] = capacity.get("max")
    try:
        res = supabase.table("map_pois").update(data).eq("id", poi_id).execute()
        if not res.data:
            raise HTTPException(status_code=404, detail=f"POI {poi_id} not found")
        return cast(Dict[str, Any], res.data[0])
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Supabase POI update error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


def delete_map_poi(poi_id: str) -> None:
    """Delete a Map Point of Interest."""
    supabase = require_supabase()
    try:
        supabase.table("map_pois").delete().eq("id", poi_id).execute()
        logger.info(f"Deleted POI {poi_id}")
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Supabase POI delete error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


# ─── Cities Index ─────────────────────────────────────────────────────────────

def list_cities() -> List[Dict[str, Any]]:
    """
    Return a deduplicated geographic search index from incidents + POIs.
    Used by the Disaster Intelligence map search bar.
    """
    supabase = require_supabase()
    results: List[Dict[str, Any]] = []
    seen: Set[str] = set()

    try:
        # Distinct districts from incidents
        inc_res = (
            supabase.table("incidents")
            .select("district, state, lat, lng")
            .execute()
        )
        district_acc: Dict[str, Dict[str, Any]] = {}
        for item in (inc_res.data or []):
            key = f"{item.get('district', '')}|{item.get('state', '')}"
            if key not in district_acc:
                district_acc[key] = {"lats": [], "lngs": [], "district": item.get("district", ""), "state": item.get("state", "")}
            if item.get("lat") and item.get("lng"):
                district_acc[key]["lats"].append(float(item["lat"]))
                district_acc[key]["lngs"].append(float(item["lng"]))

        for key, acc in district_acc.items():
            if key in seen:
                continue
            seen.add(key)
            avg_lat = sum(acc["lats"]) / len(acc["lats"]) if acc["lats"] else 4.0
            avg_lng = sum(acc["lngs"]) / len(acc["lngs"]) if acc["lngs"] else 108.0
            results.append({
                "id": f"city-{key}",
                "title": acc["district"],
                "subtitle": f"District · {acc['state']}",
                "lat": avg_lat,
                "lng": avg_lng,
            })

        # POI locations
        poi_res = supabase.table("map_pois").select("name, category, lat, lng").execute()
        for poi in (poi_res.data or []):
            poi_key = f"{poi.get('name', '')}|poi"
            if poi_key in seen:
                continue
            seen.add(poi_key)
            results.append({
                "id": f"poi-{poi_key}",
                "title": poi.get("name", ""),
                "subtitle": f"{poi.get('category', '')} · Point of Interest",
                "lat": float(poi.get("lat", 4.0)),
                "lng": float(poi.get("lng", 108.0)),
            })

        return results
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Cities index error: {e}")
        raise HTTPException(status_code=500, detail=str(e))
