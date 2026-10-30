from typing import Any, Dict, List, Optional, cast

from fastapi import HTTPException

from app.models.mission import RescueTeamCreate, RescueTeamUpdate
from app.services.base import (
    require_supabase,
    to_snake_case_dict,
    prepare_for_insert,
    get_myr_now_iso,
)
from app.core.cache import clear_cache
from app.core.logger import logger
from app.services.mission.capacity_service import load_capacity_snapshot


def _attach_capacity(teams: List[Dict[str, Any]], capacity: Dict[str, Dict[str, Any]]) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for team in teams:
        row = dict(team)
        cap = capacity.get(str(team.get("id")))
        if cap:
            row.update(cap)
            # Backward-compatible alias used by older UI code.
            row["active_mission_count"] = len(cap["active_mission_ids"])
        out.append(row)
    return out


def list_rescue_teams() -> List[Dict[str, Any]]:
    """Retrieve all active SAR squads, each with its authoritative capacity.

    Capacity (committed / available personnel, active assignment count) is
    derived from the team's OWN mission_assignments rows via capacity_service,
    so dispatching a second team never changes another team's figures.
    """
    supabase = require_supabase()
    try:
        all_teams, capacity = load_capacity_snapshot(supabase)
        active = [t for t in all_teams if t.get("is_active", True)]
        active.sort(key=lambda t: (str(t.get("name") or ""), str(t.get("id"))))
        return _attach_capacity(active, capacity)
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Supabase rescue team list error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


def get_deployable_teams() -> List[Dict[str, Any]]:
    """Eligible teams with available personnel > 0 (agent-facing; never raises)."""
    try:
        supabase = require_supabase()
        all_teams, capacity = load_capacity_snapshot(supabase)
        teams = _attach_capacity(all_teams, capacity)
        return [
            t for t in teams
            if t.get("eligible") and int(t.get("available_personnel") or 0) > 0
        ]
    except Exception as exc:
        logger.warning(f"get_deployable_teams failed: {exc}")
        raise HTTPException(status_code=503, detail="Operational data is temporarily unavailable")


def create_rescue_team(payload: RescueTeamCreate) -> Dict[str, Any]:
    """Register a new Search and Rescue (SAR) or emergency team."""
    supabase = require_supabase()

    # "agency" and "coordinates" are real rescue_teams columns but appear in
    # _VIRTUAL_DB_FIELDS (virtual on missions), so capture them before stripping.
    raw = payload.model_dump()
    agency_value = raw.get("agency")
    coords_value = raw.get("coordinates")

    data = prepare_for_insert(raw, id_prefix="TEAM")

    if agency_value:
        data["agency"] = agency_value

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
    """Locate a rescue team row by UUID or display_id (TEAM-001)."""
    if not team_id:
        return None
    clean = str(team_id).strip()

    res = supabase.table("rescue_teams").select("*").eq("id", clean).execute()
    if res.data and len(res.data) > 0:
        return cast(Dict[str, Any], res.data[0])

    res_disp = supabase.table("rescue_teams").select("*").ilike("display_id", clean).execute()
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
    """Soft delete / de-register a rescue team per refine-schema."""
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


def get_teams(status: Optional[str] = None) -> List[Dict[str, Any]]:
    """Return rescue_teams rows, optionally filtered by status (agent-facing read)."""
    try:
        supabase = require_supabase()
        query = supabase.table("rescue_teams").select("*")
        if status is not None:
            query = query.eq("status", status)
        result = query.execute()
        return list(result.data or [])
    except Exception as exc:
        logger.warning(f"get_teams failed (status={status}): {exc}")
        raise HTTPException(status_code=503, detail="Operational data is temporarily unavailable")
