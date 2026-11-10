from datetime import datetime, timezone, timedelta
from typing import Any, Dict, List, Optional, Tuple, cast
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
from app.core.cache import clear_cache, ttl_cache
from app.services.base import run_parallel
from app.core.logger import logger

# Rescue team CRUD lives in rescue_team_service; re-exported for backward compatibility.
from app.services.mission.rescue_team_service import (
    create_rescue_team,
    delete_rescue_team,
    list_rescue_teams,
    update_rescue_team,
)

_VALID_MISSION_STATUSES = {"Pending", "In Progress", "Completed", "Aborted"}


# ─── Rescue Teams ─────────────────────────────────────────────────────────────

def _find_mission_row(supabase: Any, mission_id: str) -> Optional[Dict[str, Any]]:
    """Helper to locate a mission row by UUID, display_id (MIS-001), or ILIKE match."""
    if not mission_id:
        return None
    clean = mission_id.strip()

    res = supabase.table("missions").select("*").eq("id", clean).execute()
    if res.data and len(res.data) > 0:
        return cast(Dict[str, Any], res.data[0])

    res_disp = supabase.table("missions").select("*").ilike("display_id", clean).execute()
    if res_disp.data and len(res_disp.data) > 0:
        return cast(Dict[str, Any], res_disp.data[0])

    return None


# ─── Missions ─────────────────────────────────────────────────────────────────

def _enrich_missions_with_teams_and_incident(supabase: Any, missions: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Enrich mission dictionaries with joined mission_assignments, teams, and incident details."""
    if not missions:
        return []

    mission_ids = [m["id"] for m in missions if m.get("id")]
    incident_ids = list({m["incident_id"] for m in missions if m.get("incident_id")})

    def _assignments() -> List[Dict[str, Any]]:
        if not mission_ids:
            return []
        try:
            return supabase.table("mission_assignments").select("*").in_("mission_id", mission_ids).execute().data or []
        except Exception as e:
            logger.warning(f"Could not load mission assignments: {e}")
            raise HTTPException(status_code=503, detail="Mission assignments are unavailable") from e

    def _incidents() -> Dict[str, Dict[str, Any]]:
        if not incident_ids:
            return {}
        try:
            inc_res = supabase.table("incidents").select("id, display_id, title, location, state, district, severity, status").in_("id", incident_ids).execute()
            return {inc["id"]: inc for inc in (inc_res.data or [])}
        except Exception as e:
            logger.warning(f"Could not load incidents for missions: {e}")
            raise HTTPException(status_code=503, detail="Mission incident details are unavailable") from e

    # Assignments and incidents are independent: fetch them together; teams need the assignments.
    assignment_rows, incidents_by_id = run_parallel(_assignments, _incidents)
    assignments_by_mission: Dict[str, List[Dict[str, Any]]] = {mid: [] for mid in mission_ids}
    all_team_ids: List[str] = []
    for a in assignment_rows:
        mid = a.get("mission_id")
        if mid in assignments_by_mission:
            assignments_by_mission[mid].append(a)
        tid = a.get("team_id")
        if tid:
            all_team_ids.append(tid)

    teams_by_id: Dict[str, Dict[str, Any]] = {}
    if all_team_ids:
        try:
            team_res = supabase.table("rescue_teams").select("*").in_("id", list(set(all_team_ids))).execute()
            for t in (team_res.data or []):
                teams_by_id[t["id"]] = t
        except Exception as e:
            logger.warning(f"Could not load rescue teams for missions: {e}")
            raise HTTPException(status_code=503, detail="Mission team details are unavailable") from e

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
                        "assignment_id": a.get("id"),
                        "assigned_personnel": a.get("assigned_personnel"),
                        "selection_source": a.get("selection_source"),
                        "approved_by_user_id": a.get("approved_by_user_id"),
                        "approved_at": a.get("approved_at"),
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


@ttl_cache(ttl_seconds=20.0)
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


def get_mission(mission_id: str) -> Dict[str, Any]:
    """Single enriched mission (teams + assignments + incident)."""
    supabase = require_supabase()
    row = _find_mission_row(supabase, mission_id)
    if not row:
        raise HTTPException(status_code=404, detail=f"Mission {mission_id} not found")
    enriched = _enrich_missions_with_teams_and_incident(supabase, [row])
    return enriched[0] if enriched else row


def list_missions_page(
    *, limit: int, offset: int, status_filter: Optional[str] = None, incident_id: Optional[str] = None
) -> Tuple[List[Dict[str, Any]], int]:
    """Server-side page of missions (created_at desc, id desc) and filtered total."""
    from app.services.pagination import paginate

    supabase = require_supabase()

    def build(q: Any) -> Any:
        if status_filter:
            q = q.eq("status", status_filter)
        if incident_id:
            q = q.eq("incident_id", incident_id)
        return q

    rows, total = paginate(
        supabase, "missions", "*", build,
        order=[("created_at", True), ("id", True)], limit=limit, offset=offset,
    )
    return _enrich_missions_with_teams_and_incident(supabase, rows), total


def get_rescue_recommendation(incident_id: str) -> Dict[str, Any]:
    """Latest persisted AI rescue suggestion, re-checked against current capacity."""
    from app.services.intelligence import pipeline, repository as repo
    from app.services.mission.capacity_service import load_capacity_snapshot
    from app.services.mission.rescue_team_service import _attach_capacity

    supabase = require_supabase()
    incident = pipeline.load_incident(supabase, incident_id)
    if incident is None:
        raise HTTPException(status_code=404, detail=f"Incident {incident_id} not found")
    row = repo.latest(supabase, str(incident["id"]), repo.USABLE_STATUSES)
    model = repo.to_model(row)

    # Load live capacity once; used for re-checking and live fallback
    all_teams, capacity = load_capacity_snapshot(supabase)
    teams_with_cap = _attach_capacity(all_teams, capacity)
    teams_by_id = {str(t.get("id")): t for t in teams_with_cap}

    if model is None:
        active = repo.latest(supabase, str(incident["id"]))
        analysis_status = (active or {}).get("status", "not_analysed")
        return _live_rescue_suggestion(incident, teams_by_id, capacity, analysis_status)

    rescue = dict(model.rescue_recommendation or {})
    checked = []
    for s in rescue.get("suggested_teams") or []:
        cap = capacity.get(str(s.get("team_id")), {})
        available_now = int(cap.get("available_personnel") or 0)
        checked.append({
            **s,
            "name": s.get("name") or teams_by_id.get(str(s.get("team_id")), {}).get("name"),
            "available_now": available_now,
            "eligible_now": bool(cap.get("eligible")),
            "still_feasible": bool(cap.get("eligible")) and available_now >= int(s.get("recommended_personnel") or 1),
        })

    # If persisted assessment had no teams (e.g. insufficient_evidence from seed data),
    # fall back to a live dynamic run so the wizard always shows suggestions.
    if not checked:
        live = _live_rescue_suggestion(
            incident, teams_by_id, capacity, rescue.get("status", "insufficient_evidence")
        )
        if live.get("suggested_teams"):
            return live

    return {
        "incident_id": str(incident["id"]),
        "status": rescue.get("status", "unavailable"),
        "assessment_id": model.id,
        "assessment_version": model.version,
        "generated_at": model.completed_at,
        "is_stale": model.is_stale,
        "required_personnel": rescue.get("required_personnel"),
        "required_personnel_basis": rescue.get("required_personnel_basis"),
        "covered_personnel": rescue.get("covered_personnel"),
        "shortfall_personnel": rescue.get("shortfall_personnel"),
        "mission_title": rescue.get("mission_title"),
        "mission_objective": rescue.get("mission_objective"),
        "suggested_teams": checked,
        "excluded": rescue.get("excluded") or [],
        "advisory_only": True,
        "message": rescue.get("reason"),
    }


def _live_rescue_suggestion(
    incident: Dict[str, Any],
    teams_by_id: Dict[str, Dict[str, Any]],
    capacity: Dict[str, Dict[str, Any]],
    analysis_status: str,
) -> Dict[str, Any]:
    """On-demand team suggestion using live capacity when no persisted result is available."""
    from agent.agents.rescue_agent import run_rescue
    from app.services.intelligence import deterministic as det

    inc_id = str(incident.get("id", ""))
    lat = incident.get("lat") or incident.get("latitude")
    lng = incident.get("lng") or incident.get("longitude")

    if lat is None or lng is None:
        return {
            "incident_id": inc_id,
            "status": "unavailable",
            "analysis_status": analysis_status,
            "message": "Incident coordinates are required for team suggestions.",
            "suggested_teams": [],
        }

    need, need_basis = det.required_personnel(
        det.usable_fact(incident, "severity"),
        int(incident.get("casualties_count") or 0),
        int(incident.get("affected_population") or 0),
    )

    try:
        rescue = run_rescue({
            "lat": lat,
            "lng": lng,
            "severity": det.usable_fact(incident, "severity"),
            "title": incident.get("title"),
            "district": incident.get("district"),
            "location": incident.get("location"),
            "type": incident.get("type"),
            "required_personnel": need,
        })
        ranked = [
            {"team_id": str(r.team_id), "score": r.score, "distance_km": r.distance_km}
            for r in rescue.ranked_teams
        ]
        suggestions, covered = det.suggest_teams(ranked, teams_by_id, need)
    except Exception as exc:
        logger.warning("live rescue suggestion failed for incident %s: %s", inc_id, exc)
        return {
            "incident_id": inc_id,
            "status": "unavailable",
            "analysis_status": analysis_status,
            "message": "No completed AI assessment is available for this incident yet.",
            "suggested_teams": [],
        }

    checked = []
    for s in suggestions:
        cap = capacity.get(s.team_id, {})
        available_now = int(cap.get("available_personnel") or s.available_personnel or 0)
        checked.append({
            "team_id": s.team_id,
            "display_id": s.display_id,
            "name": s.name,
            "agency": s.agency,
            "specialization": s.specialization,
            "recommended_personnel": s.recommended_personnel,
            "available_personnel": s.available_personnel,
            "available_now": available_now,
            "eligible_now": bool(cap.get("eligible")),
            "still_feasible": bool(cap.get("eligible")) and available_now >= s.recommended_personnel,
            "road_distance_km": s.road_distance_km,
            "rank_score": s.rank_score,
            "rationale": s.rationale,
        })

    status = "ok" if checked else "insufficient_evidence"
    excluded = [{"team_id": str(e.team_id), "reason": e.reason} for e in rescue.excluded]
    return {
        "incident_id": inc_id,
        "status": status,
        "assessment_id": None,
        "assessment_version": None,
        "generated_at": None,
        "is_stale": False,
        "required_personnel": need,
        "required_personnel_basis": need_basis,
        "covered_personnel": covered,
        "shortfall_personnel": max(0, need - covered),
        "mission_title": rescue.recommendation.action_text if rescue.recommendation else None,
        "mission_objective": rescue.recommendation.rationale if rescue.recommendation else None,
        "suggested_teams": checked,
        "excluded": excluded,
        "advisory_only": True,
        "message": (
            "Live suggestion based on current team capacity. Run Disaster Intelligence for a full assessment."
            if checked else "No teams with sufficient available personnel were found."
        ),
    }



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
            missing_team_ids = [team_id for team_id in team_ids if team_id not in found_team_ids]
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
            if active_assignments:
                # Double-check that remaining active assignments actually belong to open missions
                remaining_mission_ids = list({a["mission_id"] for a in active_assignments if a.get("mission_id")})
                if remaining_mission_ids:
                    m_res = supabase.table("missions").select("id, status").in_("id", remaining_mission_ids).execute()
                    open_missions = {
                        m["id"] for m in (m_res.data or [])
                        if str(m.get("status", "")).strip().lower() not in ("completed", "aborted", "cancelled", "resolved")
                    }
                    active_assignments = [a for a in active_assignments if a.get("mission_id") in open_missions]

            if not active_assignments:
                supabase.table("rescue_teams").update({
                    "status": "Available"
                }).eq("id", tid).execute()
                logger.info(f"Released rescue team {tid} back to Available status")
        except Exception as e:
            logger.warning(f"Could not release rescue team {tid}: {e}")


_WAITING_ASSIGNMENTS = ["Assigned", "Accepted"]
_ACTIVE_ASSIGNMENTS = [*_WAITING_ASSIGNMENTS, "En Route", "On Scene"]


def _send_waiting_teams(supabase: Any, mission_id: str) -> List[str]:
    """Mission-level move: only teams still waiting go En Route (never Withdrawn or Completed)."""
    rows = (supabase.table("mission_assignments").select("team_id").eq("mission_id", mission_id)
            .in_("status", _WAITING_ASSIGNMENTS).execute()).data or []
    team_ids = [r["team_id"] for r in rows if r.get("team_id")]
    if team_ids:
        (supabase.table("mission_assignments").update({"status": "En Route"}).eq("mission_id", mission_id)
         .in_("status", _WAITING_ASSIGNMENTS).execute())
        supabase.table("rescue_teams").update({"status": "En Route"}).in_("id", team_ids).execute()
    return team_ids


def mobilize_team(mission_id: str, team_id: str, current_user: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Send ONE team of a mission En Route; the other teams keep their own status.
    The mission becomes In Progress when its first team moves."""
    supabase = require_supabase()
    existing = _find_mission_row(supabase, mission_id)
    if not existing:
        raise HTTPException(status_code=404, detail=f"Mission {mission_id} not found")
    real_id = existing["id"]
    if existing.get("status") not in ("Pending", "In Progress"):
        raise HTTPException(status_code=409, detail=f"This mission is {existing.get('status')}; its teams cannot be mobilized")
    rows = (supabase.table("mission_assignments").select("*").eq("mission_id", real_id)
            .eq("team_id", team_id).limit(1).execute()).data or []
    if not rows:
        raise HTTPException(status_code=404, detail="This team is not assigned to the mission")
    assignment = rows[0]
    if assignment.get("status") not in _WAITING_ASSIGNMENTS:
        raise HTTPException(status_code=409, detail=f"This team is already {assignment.get('status')}")
    moved = (supabase.table("mission_assignments").update({"status": "En Route"}).eq("id", assignment["id"])
             .eq("status", assignment["status"]).execute()).data
    if not moved:
        raise HTTPException(status_code=409, detail="This team changed while you were working; refresh and try again")
    team_rows = supabase.table("rescue_teams").update({"status": "En Route"}).eq("id", team_id).execute().data or []
    now_iso = get_myr_now_iso()
    if existing.get("status") == "Pending":
        supabase.table("missions").update({"status": "In Progress", "updated_at": now_iso}).eq("id", real_id).execute()
    if existing.get("incident_id"):
        name = team_rows[0].get("name") if team_rows else "A team"
        user = current_user or {}
        try:
            supabase.table("incident_logs").insert({
                "incident_id": existing["incident_id"],
                "actor_user_id": user.get("id") if user.get("auth_source") != "dev_fallback" else None,
                "actor_name_snapshot": user.get("name") or "EOC Rescue Coordinator",
                "actor_role_snapshot": user.get("role") or "Rescue Coordinator",
                "actor_agency_snapshot": user.get("agency") or "NADMA EOC",
                "action": "Team Mobilized",
                "detail": f"{name} is en route ({existing.get('display_id') or existing.get('title', 'Mission')})",
                "logged_at": now_iso,
            }).execute()
        except Exception as log_err:
            logger.warning(f"Team mobilize log error: {log_err}")
    clear_cache()
    return get_mission(str(real_id))


def update_mission_status(
    mission_id: str, new_status: str, current_user: Optional[Dict[str, Any]] = None
) -> Dict[str, Any]:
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
    if new_status.strip().lower() == "completed":
        update_data["actual_completion"] = now_iso

    try:
        res = supabase.table("missions").update(update_data).eq("id", real_id).execute()
        if not res.data:
            raise HTTPException(status_code=404, detail=f"Mission {mission_id} not found")

        assign_res = supabase.table("mission_assignments").select("team_id").eq("mission_id", real_id).execute()
        assigned_team_ids = [a["team_id"] for a in (assign_res.data or []) if a.get("team_id")]
        if not assigned_team_ids and existing.get("assigned_team_id"):
            assigned_team_ids = [existing["assigned_team_id"]]

        if new_status.strip().lower() in ("completed", "resolved"):
            (supabase.table("mission_assignments").update({"status": "Completed"}).eq("mission_id", real_id)
             .in_("status", _ACTIVE_ASSIGNMENTS).execute())
            _release_teams_if_idle(supabase, assigned_team_ids, mission_id_to_exclude=real_id)
        elif new_status.strip().lower() in ("aborted", "cancelled"):
            (supabase.table("mission_assignments").update({"status": "Withdrawn"}).eq("mission_id", real_id)
             .in_("status", _ACTIVE_ASSIGNMENTS).execute())
            _release_teams_if_idle(supabase, assigned_team_ids, mission_id_to_exclude=real_id)
        elif new_status.strip().lower() in ("in progress", "en route"):
            if existing.get("status") != new_status:  # already In Progress: each team moves on its own
                moved_ids = _send_waiting_teams(supabase, real_id)
                logger.info(f"Updated rescue teams {moved_ids} status to En Route for mission {real_id}")
        elif new_status.strip().lower() == "pending":
            (supabase.table("mission_assignments").update({"status": "Assigned"}).eq("mission_id", real_id)
             .in_("status", _ACTIVE_ASSIGNMENTS).execute())
            if assigned_team_ids:
                supabase.table("rescue_teams").update({"status": "Deployed"}).in_("id", assigned_team_ids).execute()

        # Log to incident
        if existing.get("incident_id"):
            try:
                supabase.table("incident_logs").insert({
                    "incident_id": existing["incident_id"],
                    "actor_user_id": (current_user or {}).get("id") if (current_user or {}).get("auth_source") != "dev_fallback" else None,
                    "actor_name_snapshot": (current_user or {}).get("name") or "EOC Rescue Coordinator",
                    "actor_role_snapshot": (current_user or {}).get("role") or "Rescue Coordinator",
                    "actor_agency_snapshot": (current_user or {}).get("agency") or "NADMA EOC",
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
            missing_team_ids = [team_id for team_id in team_ids if team_id not in found_team_ids]
            if missing_team_ids:
                raise HTTPException(
                    status_code=404,
                    detail=f"Rescue team(s) not found: {', '.join(missing_team_ids)}",
                )
        data["updated_at"] = get_myr_now_iso()
        res = supabase.table("missions").update(data).eq("id", real_id).execute()
        if not res.data:
            raise HTTPException(status_code=404, detail=f"Mission {mission_id} not found")

        if team_ids is not None:
            wanted = list(dict.fromkeys(team_ids))
            prev = {str(t) for t in previous_team_ids}
            removed = [t for t in prev if t not in wanted]
            added = [t for t in wanted if t not in prev]
            if removed:
                supabase.table("mission_assignments").delete().eq("mission_id", real_id).in_("team_id", removed).execute()
            if added:
                logger.info(f"Adding assignments for mission {mission_id}: {added}")
                supabase.table("mission_assignments").insert(
                    [{"mission_id": real_id, "team_id": tid, "status": "Assigned"} for tid in added]
                ).execute()
                supabase.table("rescue_teams").update({"status": "Deployed"}).in_("id", added).execute()
            if removed:
                _release_teams_if_idle(supabase, removed, mission_id_to_exclude=real_id)

        if data.get("status") in ("Completed", "Aborted"):
            assignment_status = "Completed" if data["status"] == "Completed" else "Withdrawn"
            (supabase.table("mission_assignments").update({"status": assignment_status}).eq("mission_id", real_id)
             .in_("status", _ACTIVE_ASSIGNMENTS).execute())
            assign_res = supabase.table("mission_assignments").select("team_id").eq("mission_id", real_id).execute()
            assigned_team_ids = [a["team_id"] for a in (assign_res.data or []) if a.get("team_id")]
            if not assigned_team_ids and existing.get("assigned_team_id"):
                assigned_team_ids = [existing["assigned_team_id"]]
            _release_teams_if_idle(supabase, assigned_team_ids, mission_id_to_exclude=real_id)
        elif (str(data.get("status", "")).strip().lower() in ("in progress", "en route")
              and existing.get("status") != data["status"]):  # the edit form re-sends the status on every save
            _send_waiting_teams(supabase, real_id)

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
        if not assigned_team_ids and existing.get("assigned_team_id"):
            assigned_team_ids = [existing["assigned_team_id"]]

        supabase.table("missions").delete().eq("id", real_id).execute()
        _release_teams_if_idle(supabase, assigned_team_ids, mission_id_to_exclude=real_id)
        clear_cache()
        logger.info(f"Deleted mission {mission_id} ({real_id}) and released teams {assigned_team_ids}")
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Supabase mission delete error: {e}")
        raise HTTPException(status_code=500, detail=str(e))
