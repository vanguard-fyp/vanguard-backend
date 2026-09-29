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

_VALID_MISSION_STATUSES = {"Pending", "In Progress", "Completed", "Aborted"}


# ─── Rescue Teams ─────────────────────────────────────────────────────────────

def list_rescue_teams() -> List[Dict[str, Any]]:
    """Retrieve all active SAR and disaster relief squads."""
    supabase = require_supabase()
    try:
        res = (
            supabase.table("rescue_teams")
            .select("*")
            .eq("is_active", True)
            .order("name")
            .execute()
        )
        return cast(List[Dict[str, Any]], res.data or [])
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Supabase rescue team list error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


def create_rescue_team(payload: RescueTeamCreate) -> Dict[str, Any]:
    """Register a new Search and Rescue (SAR) or emergency team."""
    supabase = require_supabase()

    # Preserve fields that prepare_for_insert strips via _VIRTUAL_DB_FIELDS.
    # Both "agency" and "coordinates" are real columns on rescue_teams but appear in
    # the virtual-fields set because they are virtual on the missions table.
    raw = payload.model_dump()
    agency_value = raw.get("agency")
    coords_value = raw.get("coordinates")   # Tuple[float, float] from model_validator

    data = prepare_for_insert(raw, id_prefix="TEAM")

    # Restore agency — stripped from _VIRTUAL_DB_FIELDS but is a real rescue_teams column.
    if agency_value:
        data["agency"] = agency_value

    # Split coordinates tuple → lat / lng columns.
    # pop any remnant (shouldn't be there after stripping, but be safe).
    data.pop("coordinates", None)
    if coords_value:
        data["lat"], data["lng"] = coords_value[0], coords_value[1]

    data.pop("assigned_incident_id", None)

    if not data.get("display_id"):
        agency = (data.get("agency") or "SAR").upper()
        try:
            count_res = supabase.table("rescue_teams").select("id", count="exact").execute()
            count = (count_res.count or 0) + 1
        except Exception:
            count = 1
        data["display_id"] = f"TEAM-{agency}-{count:03d}"

    data["is_active"] = True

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

    # 2. Case-insensitive display_id match
    res_disp = supabase.table("rescue_teams").select("*").ilike("display_id", clean).execute()
    if res_disp.data and len(res_disp.data) > 0:
        return cast(Dict[str, Any], res_disp.data[0])

    return None


def _find_mission_row(supabase: Any, mission_id: str) -> Optional[Dict[str, Any]]:
    """Helper to locate a mission row by UUID, display_id (MIS-001), or ILIKE match."""
    if not mission_id:
        return None
    clean = str(mission_id).strip()

    res = supabase.table("missions").select("*").eq("id", clean).execute()
    if res.data and len(res.data) > 0:
        return cast(Dict[str, Any], res.data[0])

    res_disp = supabase.table("missions").select("*").ilike("display_id", clean).execute()
    if res_disp.data and len(res_disp.data) > 0:
        return cast(Dict[str, Any], res_disp.data[0])

    return None


def update_rescue_team(team_id: str, payload: RescueTeamUpdate) -> Dict[str, Any]:
    """Update rescue team status, location, or equipment."""
    supabase = require_supabase()
    existing = _find_team_row(supabase, team_id)
    if not existing:
        raise HTTPException(status_code=404, detail=f"Rescue team {team_id} not found")
    real_id = existing["id"]

    data = to_snake_case_dict({k: v for k, v in payload.model_dump().items() if v is not None})
    coords = data.pop("coordinates", None)
    if coords:
        data["lat"], data["lng"] = coords[0], coords[1]
    data.pop("assigned_incident_id", None)

    # Detect if any values actually changed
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
    """Soft delete / De-register a rescue team per refine-schema."""
    supabase = require_supabase()
    existing = _find_team_row(supabase, team_id)
    if not existing:
        raise HTTPException(status_code=404, detail=f"Rescue team {team_id} not found")
    real_id = existing["id"]

    try:
        supabase.table("rescue_teams").update({
            "is_active": False,
            "status": "Off Duty",
            "deleted_at": get_myr_now_iso()
        }).eq("id", real_id).execute()
        clear_cache()
        logger.info(f"Soft-deleted rescue team {team_id} ({real_id})")
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Supabase rescue team delete error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


# ─── Missions ─────────────────────────────────────────────────────────────────

def _enrich_missions_with_teams_and_incident(supabase: Any, missions: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Enrich mission dictionaries with joined mission_assignments, teams, and incident details."""
    if not missions:
        return []

    mission_ids = [m["id"] for m in missions if m.get("id")]
    incident_ids = list({m["incident_id"] for m in missions if m.get("incident_id")})

    # 1. Fetch all assignments
    assignments_by_mission: Dict[str, List[Dict[str, Any]]] = {mid: [] for mid in mission_ids}
    all_team_ids: List[str] = []
    if mission_ids:
        try:
            assign_res = supabase.table("mission_assignments").select("*").in_("mission_id", mission_ids).execute()
            for a in (assign_res.data or []):
                mid = a.get("mission_id")
                if mid in assignments_by_mission:
                    assignments_by_mission[mid].append(a)
                tid = a.get("team_id")
                if tid:
                    all_team_ids.append(tid)
        except Exception as e:
            logger.warning(f"Could not load mission assignments: {e}")

    # 2. Fetch rescue teams
    teams_by_id: Dict[str, Dict[str, Any]] = {}
    if all_team_ids:
        try:
            team_res = supabase.table("rescue_teams").select("*").in_("id", list(set(all_team_ids))).execute()
            for t in (team_res.data or []):
                teams_by_id[t["id"]] = t
        except Exception as e:
            logger.warning(f"Could not load rescue teams for missions: {e}")

    # 3. Fetch incidents
    incidents_by_id: Dict[str, Dict[str, Any]] = {}
    if incident_ids:
        try:
            inc_res = supabase.table("incidents").select("id, display_id, title, location, state, district, severity, status").in_("id", incident_ids).execute()
            for inc in (inc_res.data or []):
                incidents_by_id[inc["id"]] = inc
        except Exception as e:
            logger.warning(f"Could not load incidents for missions: {e}")

    enriched = []
    for m in missions:
        item = dict(m)
        mid = item.get("id")
        assignments = assignments_by_mission.get(mid, []) if mid is not None else []
        item_teams = []
        team_ids = []
        for a in assignments:
            tid = a.get("team_id")
            if tid:
                team_ids.append(tid)
                team_data = teams_by_id.get(tid)
                if team_data:
                    item_teams.append({
                        **team_data,
                        "assignment_status": a.get("status", "Assigned"),
                        "assignment_id": a.get("id")
                    })
                else:
                    item_teams.append({
                        "id": tid,
                        "name": f"Team {tid}",
                        "assignment_status": a.get("status", "Assigned")
                    })

        item["team_ids"] = team_ids
        item["teams"] = item_teams
        item["assignments"] = assignments

        # Backward compatibility aliases for frontend components expecting single team fields
        if item_teams:
            primary_team = item_teams[0]
            item["assigned_team_id"] = primary_team.get("id")
            item["team_name"] = primary_team.get("name")
            item["agency"] = primary_team.get("agency")
        else:
            item["assigned_team_id"] = None
            item["team_name"] = "Unassigned"
            item["agency"] = None

        incident_id = item.get("incident_id")
        if incident_id is not None:
            inc = incidents_by_id.get(incident_id)
        else:
            inc = None

        if inc:
            item["incident_title"] = inc.get("title")
            item["incident_location"] = inc.get("location")
            item["incident_state"] = inc.get("state")
            item["incident_district"] = inc.get("district")
            item["incident_display_id"] = inc.get("display_id")

        enriched.append(item)

    return enriched


def list_missions() -> List[Dict[str, Any]]:
    """Retrieve active and completed tactical disaster rescue missions."""
    supabase = require_supabase()
    try:
        res = supabase.table("missions").select("*").order("created_at", desc=True).execute()
        raw_missions = cast(List[Dict[str, Any]], res.data or [])
        return _enrich_missions_with_teams_and_incident(supabase, raw_missions)
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Supabase mission list error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


def reset_mission_assignments(mission_id: str, team_ids: List[str]) -> Dict[str, Any]:
    """
    Clear all existing assignments for a mission and replace them with the
    provided team_ids. Use this to fix missions that were wrongly assigned
    (e.g. by the broken repair function) or to re-assign teams.

    Steps:
      1. Delete all existing mission_assignments rows for this mission.
      2. Reset any previously-assigned teams back to Available (if they have no
         other active missions).
      3. Insert fresh assignments for the supplied team_ids.
      4. Mark the new teams as Deployed.
      5. Return the enriched mission dict.
    """
    supabase = require_supabase()
    existing = _find_mission_row(supabase, mission_id)
    if not existing:
        raise HTTPException(status_code=404, detail=f"Mission {mission_id} not found")
    real_id = existing["id"]

    now_iso = get_myr_now_iso()

    # 1. Fetch current assignments so we can release teams after clearing
    try:
        old_assign_res = supabase.table("mission_assignments").select("team_id").eq("mission_id", real_id).execute()
        old_team_ids = [r["team_id"] for r in (old_assign_res.data or []) if r.get("team_id")]
    except Exception as e:
        logger.warning(f"Could not fetch old assignments for mission {real_id}: {e}")
        # old_team_ids = []

    # 2. Delete stale assignments
    try:
        supabase.table("mission_assignments").delete().eq("mission_id", real_id).execute()
        logger.info(f"Cleared assignments for mission {real_id} (had {len(old_team_ids)} team(s))")
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to clear assignments: {e}")

    # 3. Release previously-assigned teams that no longer have active missions
    _release_teams_if_idle(supabase, old_team_ids, mission_id_to_exclude=real_id)

    # 4. Insert new assignments
    if team_ids:
        # Validate that all requested teams exist
        teams_res = supabase.table("rescue_teams").select("id").in_("id", team_ids).execute()
        found_ids = {t["id"] for t in (teams_res.data or [])}
        missing = [tid for tid in team_ids if tid not in found_ids]
        if missing:
            raise HTTPException(status_code=404, detail=f"Rescue team(s) not found: {', '.join(missing)}")

        logger.info(f"Inserting assignments for mission {mission_id} with team_ids: {team_ids}")
        assignments = [
            {"mission_id": real_id, "team_id": tid, "status": "Assigned", "assigned_at": now_iso}
            for tid in team_ids
        ]
        try:
            supabase.table("mission_assignments").insert(assignments).execute()
            supabase.table("rescue_teams").update({"status": "Deployed"}).in_("id", team_ids).execute()
            logger.info(f"Re-assigned mission {real_id} to teams {team_ids}")
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"Failed to insert new assignments: {e}")

    clear_cache()
    enriched = _enrich_missions_with_teams_and_incident(supabase, [existing])
    return enriched[0] if enriched else existing


def create_mission(payload: MissionCreate) -> Dict[str, Any]:
    """Dispatch a new rescue mission with one or multiple assigned teams."""
    supabase = require_supabase()

    # Extract team IDs BEFORE prepare_for_insert strips them
    raw_payload = payload.model_dump()
    team_ids: List[str] = raw_payload.get("team_ids") or []
    legacy_team_id = raw_payload.get("assigned_team_id")
    if legacy_team_id and legacy_team_id not in team_ids:
        team_ids.append(legacy_team_id)
    team_ids = list(dict.fromkeys(team_ids))  # Remove duplicates

    data = prepare_for_insert(raw_payload, id_prefix="MIS")
    now_dt = datetime.now(timezone.utc)

    # Clean display ID
    if not data.get("display_id"):
        year = now_dt.year
        try:
            count_res = supabase.table("missions").select("id", count="exact").execute()
            count = (count_res.count or 0) + 1
        except Exception:
            count = 1
        data["display_id"] = f"MIS-{year}-{count:03d}"

    
    # Strip any extra UI fields not in missions table
    data.pop("teams", None)
    data.pop("team_name", None)
    data.pop("agency", None)
    data.pop("incident_title", None)
    data.pop("incident_location", None)
    data.pop("assigned_time", None)

    # Ensure estimated_completion is ISO 8601
    est = data.get("estimated_completion", "")
    try:
        datetime.fromisoformat(str(est).replace("Z", "+00:00"))
    except (ValueError, TypeError):
        data["estimated_completion"] = (now_dt + timedelta(hours=6)).isoformat()

    try:
        # Validate incident
        incident_res = supabase.table("incidents").select("id, status, title").eq("id", data["incident_id"]).execute()
        if not incident_res.data:
            raise HTTPException(status_code=404, detail=f"Incident {data['incident_id']} not found")
        if team_ids:
            teams_res = supabase.table("rescue_teams").select("id").in_("id", team_ids).execute()
            found_team_ids = {str(team["id"]) for team in (teams_res.data or [])}
            missing_team_ids = [team_id for team_id in team_ids if str(team_id) not in found_team_ids]
            if missing_team_ids:
                raise HTTPException(
                    status_code=404,
                    detail=f"Rescue team(s) not found: {', '.join(missing_team_ids)}",
                )

        # Insert mission
        res = supabase.table("missions").insert(data).execute()
        if not res.data:
            raise HTTPException(status_code=500, detail="Failed to dispatch mission in database")
        mission = res.data[0]
        mission_id = mission["id"]

        # Insert mission assignments & update team status
        if team_ids:
            try:
                # Delete any stale rows for this mission first (handles retry / duplicate dispatch).
                supabase.table("mission_assignments").delete().eq("mission_id", mission_id).execute()

                logger.info(f"Inserting assignments for mission {mission_id} with team_ids: {team_ids}")
                assignments = [
                    {
                        "mission_id": mission_id,
                        "team_id": tid,
                        "status": "Assigned",
                        "assigned_at": now_dt.isoformat(),
                    }
                    for tid in team_ids
                ]
                assign_res = supabase.table("mission_assignments").insert(assignments).execute()
                if not assign_res.data:
                    logger.warning(f"Mission assignments insert returned no data for mission {mission_id}")
                else:
                    logger.info(f"Inserted {len(assign_res.data)} assignment(s) for mission {mission_id}")
            except Exception as assign_err:
                logger.error(f"Mission assignment insert failed for mission {mission_id}: {assign_err}")
                raise HTTPException(status_code=500, detail=f"Failed to assign teams to mission: {assign_err}")

            try:
                supabase.table("rescue_teams").update({"status": "Deployed"}).in_("id", team_ids).execute()
            except Exception as team_err:
                logger.warning(f"Team status update failed (mission still saved): {team_err}")

        # Update incident status to Responding
        try:
            supabase.table("incidents").update({"status": "Responding"}).eq("id", data["incident_id"]).execute()
        except Exception as inc_err:
            logger.warning(f"Incident status update failed (mission still saved): {inc_err}")

        # Log action
        try:
            supabase.table("incident_logs").insert({
                "incident_id": data["incident_id"],
                "actor_name_snapshot": "EOC Rescue Coordinator",
                "actor_role_snapshot": "Rescue Coordinator",
                "actor_agency_snapshot": "NADMA EOC",
                "action": "Mission Created",
                "detail": f"Mission {mission.get('display_id', mission_id)} — {data.get('title', '')} assigned to {len(team_ids)} team(s)",
                "logged_at": now_dt.isoformat(),
            }).execute()
        except Exception as log_error:
            logger.warning(f"Mission dispatch log failed: {log_error}")

        clear_cache()
        logger.info(f"Dispatched mission {mission_id} with teams {team_ids}")
        enriched = _enrich_missions_with_teams_and_incident(supabase, [mission])
        return enriched[0] if enriched else mission

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Supabase mission create error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


def _release_teams_if_idle(supabase: Any, team_ids: List[str], mission_id_to_exclude: Optional[str] = None) -> None:
    """Check if rescue teams have any remaining active missions; if not, reset status to Available."""
    if not team_ids:
        return
    for tid in team_ids:
        try:
            query = (
                supabase.table("mission_assignments")
                .select("id, status, mission_id")
                .eq("team_id", tid)
            )
            if mission_id_to_exclude:
                query = query.neq("mission_id", mission_id_to_exclude)
            res = query.execute()

            logger.info(f"Checking active assignments for team {tid}")
            active_assignments = [
                a for a in (res.data or [])
                if str(a.get("status", "")).strip().lower() in ("assigned", "accepted", "en route", "on scene", "in progress")
            ]
            if not active_assignments:
                supabase.table("rescue_teams").update({
                    "status": "Available"
                }).eq("id", tid).execute()
                logger.info(f"Released rescue team {tid} back to Available status")
        except Exception as e:
            logger.warning(f"Could not release rescue team {tid}: {e}")


def update_mission_status(mission_id: str, new_status: str) -> Dict[str, Any]:
    """Update mission progress status (Pending, In Progress, Completed, Aborted)."""
    supabase = require_supabase()
    existing = _find_mission_row(supabase, mission_id)
    if not existing:
        raise HTTPException(status_code=404, detail=f"Mission {mission_id} not found")
    real_id = existing["id"]
    if new_status not in _VALID_MISSION_STATUSES:
        raise HTTPException(status_code=422, detail=f"Unsupported mission status: {new_status}")

    now_iso = get_myr_now_iso()
    update_data: Dict[str, Any] = {"status": new_status, "updated_at": now_iso}
    if str(new_status).strip().lower() == "completed":
        update_data["actual_completion"] = now_iso

    try:
        res = supabase.table("missions").update(update_data).eq("id", real_id).execute()
        if not res.data:
            raise HTTPException(status_code=404, detail=f"Mission {mission_id} not found")

        # Fetch assigned teams for this mission
        assign_res = supabase.table("mission_assignments").select("team_id").eq("mission_id", real_id).execute()
        assigned_team_ids = [a["team_id"] for a in (assign_res.data or []) if a.get("team_id")]

        # Update assignment statuses
        if str(new_status).strip().lower() in ("completed", "resolved"):
            supabase.table("mission_assignments").update({"status": "Completed"}).eq("mission_id", real_id).execute()
            _release_teams_if_idle(supabase, assigned_team_ids, mission_id_to_exclude=real_id)
        elif str(new_status).strip().lower() in ("aborted", "cancelled"):
            supabase.table("mission_assignments").update({"status": "Withdrawn"}).eq("mission_id", real_id).execute()
            _release_teams_if_idle(supabase, assigned_team_ids, mission_id_to_exclude=real_id)
        elif str(new_status).strip().lower() == "in progress":
            supabase.table("mission_assignments").update({"status": "On Scene"}).eq("mission_id", real_id).execute()

        # Log to incident
        if existing.get("incident_id"):
            try:
                supabase.table("incident_logs").insert({
                    "incident_id": existing["incident_id"],
                    "actor_name_snapshot": "EOC Rescue Coordinator",
                    "actor_role_snapshot": "Rescue Coordinator",
                    "actor_agency_snapshot": "NADMA EOC",
                    "action": "Mission Status Updated",
                    "detail": f"{existing.get('display_id') or existing.get('title', 'Mission')} status changed to {new_status}",
                    "logged_at": now_iso,
                }).execute()
            except Exception as log_err:
                logger.warning(f"Mission status log error: {log_err}")

        clear_cache()
        enriched = _enrich_missions_with_teams_and_incident(supabase, res.data)
        return enriched[0] if enriched else res.data[0]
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

    data = {k: v for k, v in payload.model_dump(by_alias=True).items() if v is not None}
    team_ids: Optional[List[str]] = data.pop("team_ids", None)
    legacy_team_id = data.pop("assigned_team_id", None)
    if legacy_team_id and (team_ids is None or legacy_team_id not in team_ids):
        if team_ids is None:
            team_ids = [legacy_team_id]
        else:
            team_ids.append(legacy_team_id)
    if team_ids is not None:
        team_ids = list(dict.fromkeys(team_ids))

    data.pop("teams", None)
    data.pop("team_name", None)
    data.pop("agency", None)
    data.pop("incident_title", None)
    data.pop("incident_location", None)

    try:
        previous_assignments = (
            supabase.table("mission_assignments")
            .select("team_id")
            .eq("mission_id", real_id)
            .execute()
        )
        previous_team_ids = [
            assignment["team_id"]
            for assignment in (previous_assignments.data or [])
            if assignment.get("team_id")
        ]
        if team_ids:
            teams_res = supabase.table("rescue_teams").select("id").in_("id", team_ids).execute()
            found_team_ids = {str(team["id"]) for team in (teams_res.data or [])}
            missing_team_ids = [team_id for team_id in team_ids if str(team_id) not in found_team_ids]
            if missing_team_ids:
                raise HTTPException(
                    status_code=404,
                    detail=f"Rescue team(s) not found: {', '.join(missing_team_ids)}",
                )
        data["updated_at"] = get_myr_now_iso()
        res = supabase.table("missions").update(data).eq("id", real_id).execute()
        if not res.data:
            raise HTTPException(status_code=404, detail=f"Mission {mission_id} not found")

        # Update teams if provided
        if team_ids is not None:
            # Delete existing assignments
            supabase.table("mission_assignments").delete().eq("mission_id", real_id).execute()
            if team_ids:
                logger.info(f"Inserting assignments for mission {mission_id} with team_ids: {team_ids}")
                assignments = [{
                    "mission_id": real_id,
                    "team_id": tid,
                    "status": "Assigned"
                } for tid in team_ids]
                supabase.table("mission_assignments").insert(assignments).execute()
                supabase.table("rescue_teams").update({"status": "Deployed"}).in_("id", team_ids).execute()
            _release_teams_if_idle(supabase, previous_team_ids, mission_id_to_exclude=real_id)

        if data.get("status") in ("Completed", "Aborted"):
            assignment_status = "Completed" if data["status"] == "Completed" else "Withdrawn"
            supabase.table("mission_assignments").update({"status": assignment_status}).eq("mission_id", real_id).execute()
            assign_res = supabase.table("mission_assignments").select("team_id").eq("mission_id", real_id).execute()
            assigned_team_ids = [a["team_id"] for a in (assign_res.data or []) if a.get("team_id")]
            _release_teams_if_idle(supabase, assigned_team_ids, mission_id_to_exclude=real_id)

        clear_cache()
        enriched = _enrich_missions_with_teams_and_incident(supabase, res.data)
        return enriched[0] if enriched else res.data[0]
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Supabase mission update error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


def delete_mission(mission_id: str) -> None:
    """Abort or delete a mission and release assigned teams."""
    supabase = require_supabase()
    existing = _find_mission_row(supabase, mission_id)
    if not existing:
        raise HTTPException(status_code=404, detail=f"Mission {mission_id} not found")
    real_id = existing["id"]

    try:
        assign_res = supabase.table("mission_assignments").select("team_id").eq("mission_id", real_id).execute()
        assigned_team_ids = [a["team_id"] for a in (assign_res.data or []) if a.get("team_id")]

        supabase.table("missions").delete().eq("id", real_id).execute()
        _release_teams_if_idle(supabase, assigned_team_ids, mission_id_to_exclude=real_id)
        clear_cache()
        logger.info(f"Deleted mission {mission_id} ({real_id}) and released teams {assigned_team_ids}")
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Supabase mission delete error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


# ─── AI Recommendations ───────────────────────────────────────────────────────

def get_team_recommendation(team_id: str) -> Dict[str, Any]:
    """
    Retrieve the latest active AI recommendation for a team.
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
        return generate_team_recommendation(team_id)
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"AI recommendation fetch error for team {team_id}: {e}")
        raise HTTPException(status_code=500, detail=str(e))


def generate_team_recommendation(team_id: str) -> Dict[str, Any]:
    """Compute and persist an AI recommendation for a team."""
    supabase = require_supabase()
    try:
        team_res = supabase.table("rescue_teams").select("*").eq("id", team_id).single().execute()
        if not team_res.data:
            raise HTTPException(status_code=404, detail=f"Team {team_id} not found")
        team = cast(Dict[str, Any], team_res.data)

        # Find any active mission assignment for this team
        assign_res = (
            supabase.table("mission_assignments")
            .select("mission_id, missions(id, title, incident_id, priority, status)")
            .eq("team_id", team_id)
            .neq("status", "Completed")
            .limit(1)
            .execute()
        )
        incident: Dict[str, Any] = {}
        if assign_res.data and len(assign_res.data) > 0:
            m_data = assign_res.data[0].get("missions") or {}
            inc_id = m_data.get("incident_id")
            if inc_id:
                inc_res = supabase.table("incidents").select("*").eq("id", inc_id).single().execute()
                incident = cast(Dict[str, Any], inc_res.data or {})

        status = team.get("status", "Available")
        severity = incident.get("severity", "Low")
        personnel = team.get("personnel_count", 0)
        ai_score = incident.get("ai_priority_score", 0)

        if status == "Deployed" and severity in ("Critical", "High"):
            action_text = f"Maintain tactical SAR deployment at {incident.get('location', 'assigned area')}. Request support if casualty numbers rise."
            confidence = min(90, 60 + int((ai_score or 50) * 0.3))
            risk_level = "High" if severity == "Critical" else "Medium"
        elif status == "Available" and ai_score and ai_score > 70:
            action_text = f"Priority standby. High risk of dispatch to {incident.get('location', 'escalating area')}."
            confidence = min(85, 50 + int(ai_score * 0.35))
            risk_level = "High"
        elif status == "Off Duty":
            action_text = "Squad off duty. Equipment check and readiness roster pending."
            confidence = 75
            risk_level = "Low"
        else:
            action_text = f"Maintain readiness. Unit positioned at {team.get('current_location', 'base station')}."
            confidence = 65
            risk_level = "Low" if personnel >= 10 else "Medium"

        rationale = (
            f"Team {team.get('name', team_id)} ({team.get('agency', '')}) "
            f"currently {status.lower()} with {personnel} personnel. "
        )
        if incident:
            rationale += (
                f"Assigned incident at {incident.get('location', '')} "
                f"(Severity: {severity}, AI Priority: {ai_score or 0}/100)."
            )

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
