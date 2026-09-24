from datetime import datetime, timezone, timedelta
from typing import Any, Dict, List, Optional, cast
from fastapi import HTTPException

from app.models.mission import (
    MissionCreate,
    MissionUpdate,
    RescueTeamCreate,
    RescueTeamUpdate,
)
from app.services.base import (
    require_supabase,
    to_snake_case_dict,
    prepare_for_insert,
    strip_virtual_fields,
    get_myr_now_iso,
)
from app.core.cache import clear_cache
from app.core.logger import logger


# ─── Rescue Teams ─────────────────────────────────────────────────────────────

def list_rescue_teams() -> List[Dict[str, Any]]:
    """Retrieve all SAR and disaster relief squads."""
    supabase = require_supabase()
    try:
        res = supabase.table("rescue_teams").select("*").neq("status", "Deleted").order("name").execute()
        return cast(List[Dict[str, Any]], res.data or [])
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Supabase rescue team list error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


def create_rescue_team(payload: RescueTeamCreate) -> Dict[str, Any]:
    """Register a new Search and Rescue (SAR) or emergency team."""
    supabase = require_supabase()
    data = prepare_for_insert(payload.model_dump(), id_prefix="TEAM")
    coords = data.pop("coordinates", None)
    if coords:
        data["lat"], data["lng"] = coords[0], coords[1]

    if not data.get("display_id"):
        agency = (data.get("agency") or "SAR").upper()
        try:
            count_res = supabase.table("rescue_teams").select("id", count="exact").execute()
            count = (count_res.count or 0) + 1
        except Exception:
            count = 1
        data["display_id"] = f"TEAM-{agency}-{count:03d}"

    try:
        res = supabase.table("rescue_teams").insert(data).execute()
        if not res.data:
            raise HTTPException(status_code=500, detail="Failed to create rescue team in database")
        clear_cache()
        return cast(Dict[str, Any], res.data[0])
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Supabase rescue team create error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


def _find_team_row(supabase: Any, team_id: str) -> Optional[Dict[str, Any]]:
    """Helper to locate a rescue team row by UUID, display_id (TEAM-001), or ILIKE match."""
    if not team_id:
        return None
    clean = str(team_id).strip()

    # 1. Exact ID
    res = supabase.table("rescue_teams").select("*").eq("id", clean).execute()
    if res.data and len(res.data) > 0:
        return cast(Dict[str, Any], res.data[0])

    # 2. Case-insensitive display_id match (TEAM-001)
    res_disp = supabase.table("rescue_teams").select("*").ilike("display_id", clean).execute()
    if res_disp.data and len(res_disp.data) > 0:
        return cast(Dict[str, Any], res_disp.data[0])

    # 3. Case-insensitive partial / prefix match on id
    res_part = supabase.table("rescue_teams").select("*").ilike("id", f"%{clean}%").execute()
    if res_part.data and len(res_part.data) > 0:
        return cast(Dict[str, Any], res_part.data[0])

    return None


def _find_mission_row(supabase: Any, mission_id: str) -> Optional[Dict[str, Any]]:
    """Helper to locate a mission row by UUID, display_id (MIS-001), or ILIKE match."""
    if not mission_id:
        return None
    clean = str(mission_id).strip()

    # 1. Exact ID
    res = supabase.table("missions").select("*").eq("id", clean).execute()
    if res.data and len(res.data) > 0:
        return cast(Dict[str, Any], res.data[0])

    # 2. Case-insensitive display_id match (MIS-001)
    res_disp = supabase.table("missions").select("*").ilike("display_id", clean).execute()
    if res_disp.data and len(res_disp.data) > 0:
        return cast(Dict[str, Any], res_disp.data[0])

    # 3. Case-insensitive partial / prefix match on id
    res_part = supabase.table("missions").select("*").ilike("id", f"%{clean}%").execute()
    if res_part.data and len(res_part.data) > 0:
        return cast(Dict[str, Any], res_part.data[0])

    return None


def update_rescue_team(team_id: str, payload: RescueTeamUpdate) -> Dict[str, Any]:
    """Update rescue team status, location, or assigned incident only if changes are detected."""
    supabase = require_supabase()
    existing = _find_team_row(supabase, team_id)
    if not existing:
        raise HTTPException(status_code=404, detail=f"Rescue team {team_id} not found")
    real_id = existing["id"]

    data = to_snake_case_dict({k: v for k, v in payload.model_dump().items() if v is not None})
    coords = data.pop("coordinates", None)
    if coords:
        data["lat"], data["lng"] = coords[0], coords[1]

    # Detect if any values actually changed compared to existing row
    has_changes = False
    for k, v in data.items():
        if k not in existing:
            has_changes = True
            break
        exist_val = existing[k]
        if isinstance(v, list) and isinstance(exist_val, list):
            if v != exist_val:
                has_changes = True
                break
        elif str(v) != str(exist_val):
            has_changes = True
            break

    if not has_changes:
        logger.info(f"No changes detected for rescue team {team_id}, skipping DB update.")
        return existing

    data["updated_at"] = get_myr_now_iso()
    try:
        res = supabase.table("rescue_teams").update(data).eq("id", real_id).execute()
        if not res.data:
            raise HTTPException(status_code=404, detail=f"Rescue team {team_id} not found")
        clear_cache()
        return cast(Dict[str, Any], res.data[0])
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Supabase rescue team update error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


def delete_rescue_team(team_id: str) -> None:
    """Soft delete / De-register a rescue team."""
    supabase = require_supabase()
    existing = _find_team_row(supabase, team_id)
    if not existing:
        raise HTTPException(status_code=404, detail=f"Rescue team {team_id} not found")
    real_id = existing["id"]

    try:
        supabase.table("rescue_teams").update({"status": "Deleted"}).eq("id", real_id).execute()
        clear_cache()
        logger.info(f"Soft-deleted rescue team {team_id} ({real_id})")
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Supabase rescue team delete error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


# ─── Missions ─────────────────────────────────────────────────────────────────

def list_missions() -> List[Dict[str, Any]]:
    """Retrieve active and completed tactical disaster rescue missions."""
    supabase = require_supabase()
    try:
        res = supabase.table("missions").select("*").order("assigned_time", desc=True).execute()
        return cast(List[Dict[str, Any]], res.data or [])
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Supabase mission list error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


def create_mission(payload: MissionCreate) -> Dict[str, Any]:
    """Dispatch a new rescue mission and mark the assigned team as Deployed."""
    supabase = require_supabase()
    # prepare_for_insert: converts camelCase→snake_case, strips None values,
    # removes virtual fields (e.g. display_id), and auto-generates clean ID.
    data = prepare_for_insert(payload.model_dump(), id_prefix="MIS")
    now_dt = datetime.now(timezone.utc)
    data["assigned_time"] = data.get("assigned_time") or now_dt.isoformat()

    # Ensure estimated_completion is always a valid ISO 8601 timestamp.
    # The frontend may send a human-readable string like 'Within 6 hours'.
    est = data.get("estimated_completion", "")
    try:
        datetime.fromisoformat(str(est).replace("Z", "+00:00"))
    except (ValueError, TypeError):
        # Not a valid timestamp — derive from assigned_time + 6 hours default
        hours = 6
        data["estimated_completion"] = (now_dt + timedelta(hours=hours)).isoformat()

    try:
        incident_res = supabase.table("incidents").select("id,status").eq("id", data["incident_id"]).execute()
        if not incident_res.data:
            raise HTTPException(status_code=404, detail=f"Incident {data['incident_id']} not found")
        if incident_res.data[0].get("status") not in ("Verified", "Responding"):
            raise HTTPException(status_code=409, detail="Only verified or responding incidents can receive a mission")

        team_res = supabase.table("rescue_teams").select("id,status").eq("id", data["assigned_team_id"]).execute()
        if not team_res.data:
            raise HTTPException(status_code=404, detail=f"Rescue team {data['assigned_team_id']} not found")
        if team_res.data[0].get("status") != "Available":
            raise HTTPException(status_code=409, detail="Selected rescue team is no longer available")

        res = supabase.table("missions").insert(data).execute()
        if not res.data:
            raise HTTPException(status_code=500, detail="Failed to dispatch mission in database")
        
        # Mark the assigned team as Deployed in Supabase
        if data.get("assigned_team_id"):
            supabase.table("rescue_teams").update({
                "status": "Deployed",
                "assigned_incident_id": data.get("incident_id"),
            }).eq("id", data.get("assigned_team_id")).execute()
        supabase.table("incidents").update({"status": "Responding"}).eq("id", data["incident_id"]).execute()
        try:
            supabase.table("incident_logs").insert({
                "incident_id": data["incident_id"], "actor": "EOC Rescue Coordinator",
                "action": "Rescue Mission Dispatched", "detail": f"{data.get('team_name', '')} assigned to {data.get('title', '')}",
                "logged_at": now_dt.isoformat(),
            }).execute()
        except Exception as log_error:
            logger.warning(f"Mission dispatch log failed: {log_error}")
            
        clear_cache()
        logger.info(f"Dispatched mission {res.data[0]['id']} to team {data.get('assigned_team_id')}")
        return cast(Dict[str, Any], res.data[0])

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Supabase mission create error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


def _release_team_if_idle(supabase: Any, team_id: Optional[str], mission_id_to_exclude: Optional[str] = None) -> None:
    """Check if a rescue team has any remaining active missions; if not, reset status to Available."""
    if not team_id:
        return
    try:
        query = supabase.table("missions").select("id, status").eq("assigned_team_id", team_id)
        if mission_id_to_exclude:
            query = query.neq("id", mission_id_to_exclude)
        res = query.execute()
        active_missions = [
            m for m in (res.data or [])
            if str(m.get("status", "")).strip().lower() in ("in progress", "in_progress", "pending", "active", "dispatched", "en route")
        ]
        if not active_missions:
            supabase.table("rescue_teams").update({
                "status": "Available",
                "assigned_incident_id": None,
            }).eq("id", team_id).execute()
            logger.info(f"Released rescue team {team_id} back to Available status")
    except Exception as e:
        logger.warning(f"Could not release rescue team {team_id}: {e}")


def update_mission_status(mission_id: str, new_status: str) -> Dict[str, Any]:
    """Update mission progress status (Pending, In Progress, Completed, Aborted)."""
    supabase = require_supabase()
    existing = _find_mission_row(supabase, mission_id)
    if not existing:
        raise HTTPException(status_code=404, detail=f"Mission {mission_id} not found")
    real_id = existing["id"]
    assigned_team_id = existing.get("assigned_team_id")

    try:
        res = supabase.table("missions").update({"status": new_status}).eq("id", real_id).execute()
        if not res.data:
            raise HTTPException(status_code=404, detail=f"Mission {mission_id} not found")

        # If mission completed or aborted, return assigned team to Available
        if str(new_status).strip().lower() in ("completed", "aborted", "cancelled", "finished", "resolved"):
            _release_team_if_idle(supabase, assigned_team_id, mission_id_to_exclude=real_id)
            if existing.get("incident_id"):
                try:
                    supabase.table("incident_logs").insert({
                        "incident_id": existing["incident_id"],
                        "actor": "EOC Rescue Coordinator",
                        "action": f"Mission {new_status}",
                        "detail": f"{existing.get('title', 'Mission')} marked as {new_status}",
                        "logged_at": datetime.now(timezone.utc).isoformat(),
                    }).execute()
                except Exception as log_err:
                    logger.warning(f"Mission status log error: {log_err}")

        clear_cache()
        return cast(Dict[str, Any], res.data[0])
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Supabase mission status update error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


def update_mission(mission_id: str, payload: MissionUpdate) -> Dict[str, Any]:
    """Update details or status of a tactical mission."""
    supabase = require_supabase()
    existing = _find_mission_row(supabase, mission_id)
    if not existing:
        raise HTTPException(status_code=404, detail=f"Mission {mission_id} not found")
    real_id = existing["id"]
    assigned_team_id = existing.get("assigned_team_id")

    data = {k: v for k, v in payload.model_dump(by_alias=True).items() if v is not None}
    try:
        res = supabase.table("missions").update(data).eq("id", real_id).execute()
        if not res.data:
            raise HTTPException(status_code=404, detail=f"Mission {mission_id} not found")

        if data.get("status") in ("Completed", "Aborted"):
            _release_team_if_idle(supabase, assigned_team_id, mission_id_to_exclude=real_id)

        clear_cache()
        return cast(Dict[str, Any], res.data[0])
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Supabase mission update error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


def delete_mission(mission_id: str) -> None:
    """Abort or delete a mission."""
    supabase = require_supabase()
    existing = _find_mission_row(supabase, mission_id)
    if not existing:
        raise HTTPException(status_code=404, detail=f"Mission {mission_id} not found")
    real_id = existing["id"]
    assigned_team_id = existing.get("assigned_team_id")

    try:
        supabase.table("missions").delete().eq("id", real_id).execute()
        _release_team_if_idle(supabase, assigned_team_id, mission_id_to_exclude=real_id)
        clear_cache()
        logger.info(f"Deleted mission {mission_id} ({real_id}) and released team {assigned_team_id}")
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Supabase mission delete error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


# ─── AI Recommendations ───────────────────────────────────────────────────────

def get_team_recommendation(team_id: str) -> Dict[str, Any]:
    """
    Retrieve the latest active AI recommendation for a team.
    Returns the stored record from ai_recommendations table.
    If none exists, triggers generation and returns the new record.
    """
    supabase = require_supabase()
    try:
        res = (
            supabase.table("ai_recommendations")
            .select("*")
            .eq("entity_type", "team")
            .eq("entity_id", team_id)
            .eq("is_active", True)
            .order("generated_at", desc=True)
            .limit(1)
            .execute()
        )
        if res.data:
            return cast(Dict[str, Any], res.data[0])
        # None exists — generate and return
        return generate_team_recommendation(team_id)
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"AI recommendation fetch error for team {team_id}: {e}")
        raise HTTPException(status_code=500, detail=str(e))


def generate_team_recommendation(team_id: str) -> Dict[str, Any]:
    """
    Compute and persist an AI recommendation for a team.
    Phase 1: Rule-based computation stored with model_used='rule-based-v1'.
    Phase 2 (future): Replace inner logic with LLM call + SSE streaming tokens.
    Architecture is streaming-ready via stream_status + is_streaming fields.
    """
    supabase = require_supabase()
    try:
        # Fetch team data
        team_res = supabase.table("rescue_teams").select("*").eq("id", team_id).single().execute()
        if not team_res.data:
            raise HTTPException(status_code=404, detail=f"Team {team_id} not found")
        team = cast(Dict[str, Any], team_res.data)

        # Fetch assigned incident (if any)
        incident: Dict[str, Any] = {}
        if team.get("assigned_incident_id"):
            inc_res = (
                supabase.table("incidents")
                .select("*")
                .eq("id", team["assigned_incident_id"])
                .single()
                .execute()
            )
            incident = cast(Dict[str, Any], inc_res.data or {})

        # ── Rule-based computation ─────────────────────────────────────────────
        status = team.get("status", "Standby")
        severity = incident.get("severity", "Low")
        personnel = team.get("personnel_count", 0)
        ai_score = incident.get("ai_priority_score", 0)

        if status == "Deployed" and severity in ("Extreme", "High"):
            action_text = f"Maintain current deployment at {incident.get('location', 'assigned area')}. Request additional personnel if needed."
            confidence = min(90, 60 + int(ai_score * 0.3))
            risk_level = "High" if severity == "Extreme" else "Medium"
        elif status == "Standby" and ai_score > 70:
            action_text = f"Deploy immediately to {incident.get('location', 'high-priority incident')}. Situation is deteriorating."
            confidence = min(85, 50 + int(ai_score * 0.35))
            risk_level = "High"
        elif status == "Returning" or status == "Demobilised":
            action_text = "Team returning from deployment. Conduct equipment inspection and prepare for next dispatch."
            confidence = 75
            risk_level = "Low"
        else:
            action_text = f"Maintain readiness. Monitor situation at {incident.get('location', 'assigned district')}."
            confidence = 65
            risk_level = "Low" if personnel >= 10 else "Medium"

        rationale = (
            f"Team {team.get('name', team_id)} ({team.get('agency', '')}) "
            f"currently {status.lower()} with {personnel} personnel. "
        )
        if incident:
            rationale += (
                f"Assigned to {incident.get('type', 'incident')} at {incident.get('location', '')} "
                f"(Severity: {severity}, AI Priority: {ai_score:.0f}/100)."
            )
        # ─────────────────────────────────────────────────────────────────────

        # Deactivate any previous recommendations for this team
        supabase.table("ai_recommendations").update({"is_active": False}).eq(
            "entity_type", "team"
        ).eq("entity_id", team_id).execute()

        now_iso = datetime.now(timezone.utc).isoformat()

        rec_data = {
            "entity_type": "team",
            "entity_id": team_id,
            "action_text": action_text,
            "rationale": rationale,
            "confidence": confidence,
            "risk_level": risk_level,
            "stream_status": "complete",
            "model_used": "rule-based-v1",
            "is_streaming": False,
            "generated_at": now_iso,
            "completed_at": now_iso,
            "is_active": True,
        }

        rec_res = supabase.table("ai_recommendations").insert(rec_data).execute()
        if not rec_res.data:
            raise HTTPException(status_code=500, detail="Failed to persist AI recommendation")

        logger.info(f"Generated recommendation for team {team_id}")
        return cast(Dict[str, Any], rec_res.data[0])

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"AI recommendation generation error for team {team_id}: {e}")
        raise HTTPException(status_code=500, detail=str(e))
