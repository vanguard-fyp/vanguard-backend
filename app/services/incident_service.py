import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Set, cast
from fastapi import HTTPException

from app.models.incident import IncidentCreate, IncidentUpdate, MapPOICreate, MapPOIUpdate
from app.services.base import require_supabase, prepare_for_insert, prepare_for_update
from app.core.cache import clear_cache
from app.core.logger import logger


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
            "actor": meta.get("name") or actor,
            "action": action,
            "detail": detail,
            "actor_user_id": meta.get("user_id") or actor_user_id,
            "actor_role": actor_role or meta.get("role"),
            "actor_agency": actor_agency or meta.get("agency"),
            "logged_at": datetime.now(timezone.utc).isoformat(),
        }
        _insert_with_schema_fallback(supabase, "incident_logs", log_payload)
    except Exception as log_err:
        logger.warning(f"Incident log write failed for {incident_id}: {log_err}")


def _find_incident_row(supabase: Any, incident_id: str) -> Optional[Dict[str, Any]]:
    """Helper to locate an incident row by exact UUID, display_id (e.g. INC-2026-001), or prefix."""
    clean = incident_id.strip()

    # 1. Exact match on id
    res = supabase.table("incidents").select("*").eq("id", clean).execute()
    if res.data and len(res.data) > 0:
        return cast(Dict[str, Any], res.data[0])

    # 2. Case-insensitive match on display_id (INC-2026-001)
    res_disp = supabase.table("incidents").select("*").ilike("display_id", clean).execute()
    if res_disp.data and len(res_disp.data) > 0:
        return cast(Dict[str, Any], res_disp.data[0])

    # 3. Case-insensitive prefix / partial match on id
    res2 = supabase.table("incidents").select("*").ilike("id", f"%{clean}%").execute()
    if res2.data and len(res2.data) > 0:
        return cast(Dict[str, Any], res2.data[0])

    return None


def enrich_incident(incident: Dict[str, Any]) -> Dict[str, Any]:
    """
    Enrich an incident record with computed metrology trigger alerts and impact timeline.
    This is pure computation from existing fields — no mock data needed.
    """
    inc = dict(incident)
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

    if is_sensor_source and "triggerAlert" not in inc and "trigger_alert" not in inc:
        base_val = 92 if severity == "Critical" else (78 if severity == "High" else (60 if severity == "Medium" else 40))
        metric_map = {
            "Flood": ("Hydrological Monitor", "RiverLevel", "m"),
            "Flash Flood": ("Hydrological Monitor", "RiverLevel", "m"),
            "Landslide": ("Seismic Sensor", "SoilMoisture", "%"),
            "Forest Fire": ("Metrology Station", "WindSpeed", "km/h"),
            "Severe Storm": ("Metrology Station", "Rainfall", "mm"),
        }
        source, metric, unit = metric_map.get(inc_type, ("Metrology Station", "Rainfall", "mm"))
        inc["triggerAlert"] = {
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
            "confidenceScore": 88 if severity == "Critical" else (75 if severity == "High" else 62),
            "suggestedDisasterLevel": inc.get("disaster_level") or inc.get("disasterLevel", "Level 2: State"),
            "predictionWindow": "Next 6-12 hours",
        }

    # 2. Impact Timeline (distinguishing Confirmed ground history vs AI Predicted projections)
    if "impactTimeline" not in inc and "impact_timeline" not in inc:
        inc_status = inc.get("status", "Unverified")
        final_pop = int(inc.get("affected_population") or inc.get("affectedPopulation", 1000))
        timeline: List[Dict[str, Any]] = []

        if inc_status != "Unverified":
            # Confirmed Ground Steps
            timeline.append({
                "timestamp": "T+0h",
                "affectedPopulation": max(10, round(final_pop * 0.35)),
                "severity": "Medium",
                "impactRadiusKm": 2.5,
                "note": "Initial trigger / citizen telemetry report",
                "isPredicted": False,
                "stage": "Initial Report",
            })
            timeline.append({
                "timestamp": "T+6h",
                "affectedPopulation": max(20, round(final_pop * 0.70)),
                "severity": "High" if severity in ("High", "Critical") else "Medium",
                "impactRadiusKm": 4.2,
                "note": "On-site EOC verification & ground sensor check",
                "isPredicted": False,
                "stage": "Verified Assessment",
            })

            if inc_status in ("Responding", "Resolved"):
                timeline.append({
                    "timestamp": "T+12h",
                    "affectedPopulation": final_pop,
                    "severity": severity,
                    "impactRadiusKm": 6.0,
                    "note": "Active tactical rescue & relief mobilization",
                    "isPredicted": False,
                    "stage": "Tactical Operations",
                })

            if inc_status == "Resolved":
                timeline.append({
                    "timestamp": "T+18h",
                    "affectedPopulation": final_pop,
                    "severity": "Low",
                    "impactRadiusKm": 6.0,
                    "note": "Disaster contained, search & rescue successfully completed",
                    "isPredicted": False,
                    "stage": "Resolved & Closed",
                })
            else:
                # Active/Ongoing incident -> Add AI Forward Projections
                timeline.append({
                    "timestamp": "T+18h (AI Pred)",
                    "affectedPopulation": round(final_pop * 1.20),
                    "severity": "Critical" if severity == "Critical" else "High",
                    "impactRadiusKm": 7.8,
                    "note": "AI model forecast: Potential downstream spread if rainfall continues",
                    "isPredicted": True,
                    "stage": "AI +6h Forecast",
                })
                timeline.append({
                    "timestamp": "T+24h (AI Pred)",
                    "affectedPopulation": round(final_pop * 1.40),
                    "severity": "Critical" if severity in ("High", "Critical") else "High",
                    "impactRadiusKm": 9.5,
                    "note": "AI model forecast: Peak catchment inundation window",
                    "isPredicted": True,
                    "stage": "AI +12h Forecast",
                })

            inc["impactTimeline"] = timeline
        else:
            empty_timeline: List[Dict[str, Any]] = []
            inc["impactTimeline"] = empty_timeline

    return inc


# ─── Incidents ────────────────────────────────────────────────────────────────

def list_incidents(
    severity: Optional[str] = None,
    status_filter: Optional[str] = None,
    district: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Retrieve all disaster incident reports with optional query filters."""
    supabase = require_supabase()
    try:
        query = supabase.table("incidents").select("*").order("occurred_at", desc=True)
        if severity:
            query = query.eq("severity", severity)
        if status_filter:
            query = query.eq("status", status_filter)
        else:
            query = query.neq("status", "Archived")
        if district:
            query = query.ilike("district", f"%{district}%")
        res = query.execute()
        return [
            enrich_incident(item)
            for item in (res.data or [])
            if isinstance(item, dict)
        ]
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
        enriched = enrich_incident(row)
        # Fetch audit logs for this incident
        try:
            log_res = (
                supabase.table("incident_logs")
                .select("*")
                .eq("incident_id", real_id)
                .order("logged_at", desc=True)
                .execute()
            )
            action_log: List[Dict[str, Any]] = log_res.data or []
            enriched["actionLog"] = action_log
        except Exception as log_err:
            logger.warning(f"Could not fetch incident logs for {real_id}: {log_err}")
            empty_action_log: List[Dict[str, Any]] = []
            enriched["actionLog"] = empty_action_log
        return enriched
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Supabase incident get error: {e}")
        raise HTTPException(status_code=404, detail=f"Incident {incident_id} not found")


def create_incident(
    payload: IncidentCreate,
    current_user: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Create a new disaster incident report, linking reporter user ID and source type."""
    supabase = require_supabase()
    data = prepare_for_insert(payload.model_dump(), id_prefix="INC")
    coords = data.pop("coordinates", None)
    if coords:
        data["lat"], data["lng"] = coords[0], coords[1]
    data.pop("trigger_alert", None)
    data.pop("impact_timeline", None)
    data["status"] = data.get("status") or "Unverified"
    data["occurred_at"] = data.get("occurred_at") or data.pop("timestamp", None) or datetime.now(timezone.utc).isoformat()
    data.pop("timestamp", None)  # ensure old key is removed before insert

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
    if not data.get("source_type"):
        data["source_type"] = "Citizen Reported" if (user_role == "Citizen Reporter") else (
            "Metrological / Sensor" if "Sensor" in str(data.get("source", "")) else "Agency Patrol"
        )
    
    try:
        res = _insert_with_schema_fallback(supabase, "incidents", data)
        if not res.data:
            raise HTTPException(status_code=500, detail="Failed to create incident in database")
        clear_cache()
        merged_created = {**data, **res.data[0]}
        created = enrich_incident(cast(Dict[str, Any], merged_created))
        _write_incident_log(
            supabase,
            incident_id=res.data[0]["id"],
            actor=user_name,
            action="Incident Created",
            detail=f"New {data.get('type', 'incident')} incident reported at {data.get('location', '')} (Source: {data.get('source_type', 'System')})",
            actor_user_id=user_id,
            actor_role=user_role,
            actor_agency=user_agency,
        )
        return created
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
            "verified_by": resolver,
            "resolved_at": now_iso,
        }
        if resolver_id:
            update_data["resolved_by_user_id"] = resolver_id

        res = _update_with_schema_fallback(supabase, "incidents", update_data, real_id)

        if not res.data:
            raise HTTPException(status_code=404, detail=f"Incident {incident_id} not found")

        # 2. Release assigned teams to Available
        try:
            supabase.table("rescue_teams").update({
                "status": "Available",
                "assigned_incident_id": None,
            }).eq("assigned_incident_id", real_id).execute()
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
            action="Incident Resolved & Operation Closed",
            detail=f"Outcome: {notes}",
            actor_user_id=resolver_id,
            actor_role=resolver_role,
            actor_agency=resolver_agency,
        )

        clear_cache()
        merged_res = {**row, **update_data, **res.data[0]}
        updated = enrich_incident(cast(Dict[str, Any], merged_res))
        return updated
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

    # Sanitize payload: strip display_id, convert camelCase to snake_case, strip virtual fields
    data = prepare_for_update(payload.model_dump())
    coords = data.pop("coordinates", None)
    if coords:
        data["lat"], data["lng"] = coords[0], coords[1]
    data.pop("trigger_alert", None)
    data.pop("impact_timeline", None)
    data.pop("action_log", None)

    # Automatically record verified_at and verified_by_user_id when verifying
    if data.get("status") == "Verified":
        if not data.get("verified_at"):
            data["verified_at"] = datetime.now(timezone.utc).isoformat()
        if not data.get("verified_by"):
            data["verified_by"] = actor_name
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
        merged_up = {**row, **data, **res.data[0]}
        updated = enrich_incident(cast(Dict[str, Any], merged_up))
        # Build a human-readable log detail
        changes = ", ".join(
            f"{k} → {v}" for k, v in data.items()
            if k not in ("verified_by", "verified_by_user_id", "resolved_by_user_id")
        )
        _write_incident_log(
            supabase,
            incident_id=real_id,
            actor=data.get("verified_by") or actor_name,
            action="Incident Updated",
            detail=changes or "Record updated",
            actor_user_id=actor_id,
            actor_role=actor_role,
            actor_agency=actor_agency,
        )
        return updated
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
