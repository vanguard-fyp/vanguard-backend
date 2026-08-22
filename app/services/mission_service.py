from datetime import datetime, timezone
from typing import Any, Dict, List, cast
from fastapi import HTTPException

from app.models.mission import (
    MissionCreate,
    MissionUpdate,
    RescueTeamCreate,
    RescueTeamUpdate,
)
from app.services.base import require_supabase
from app.core.cache import clear_cache
from app.core.logger import logger


# ─── Rescue Teams ─────────────────────────────────────────────────────────────

def list_rescue_teams() -> List[Dict[str, Any]]:
    """Retrieve all SAR and disaster relief squads."""
    supabase = require_supabase()
    try:
        res = supabase.table("rescue_teams").select("*").order("name").execute()
        return cast(List[Dict[str, Any]], res.data or [])
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Supabase rescue team list error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


def create_rescue_team(payload: RescueTeamCreate) -> Dict[str, Any]:
    """Register a new Search and Rescue (SAR) or emergency team."""
    supabase = require_supabase()
    data = payload.model_dump(by_alias=True)
    coords = data.pop("coordinates", None)
    if coords:
        data["lat"], data["lng"] = coords[0], coords[1]

    if "id" not in data or not data["id"]:
        agency = payload.agency or "TEAM"
        count_res = supabase.table("rescue_teams").select("id", count="exact").execute()
        count = (count_res.count or 0) + 1
        data["id"] = f"TEAM-{agency}-{count:02d}"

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


def update_rescue_team(team_id: str, payload: RescueTeamUpdate) -> Dict[str, Any]:
    """Update rescue team status, location, or assigned incident."""
    supabase = require_supabase()
    data = {k: v for k, v in payload.model_dump(by_alias=True).items() if v is not None}
    coords = data.pop("coordinates", None)
    if coords:
        data["lat"], data["lng"] = coords[0], coords[1]
    try:
        res = supabase.table("rescue_teams").update(data).eq("id", team_id).execute()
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
    """De-register a rescue team."""
    supabase = require_supabase()
    try:
        supabase.table("rescue_teams").delete().eq("id", team_id).execute()
        clear_cache()
        logger.info(f"Deleted rescue team {team_id}")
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
    data = payload.model_dump(by_alias=True)
    data["assigned_time"] = data.get("assigned_time") or datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S+08")
    data["estimated_completion"] = data.get("estimated_completion") or "Within 6 hours"

    if "id" not in data or not data["id"]:
        count_res = supabase.table("missions").select("id", count="exact").execute()
        count = (count_res.count or 0) + 1
        data["id"] = f"MIS-2026-{count + 800:03d}"

    try:
        res = supabase.table("missions").insert(data).execute()
        if not res.data:
            raise HTTPException(status_code=500, detail="Failed to dispatch mission in database")
        
        # Mark the assigned team as Deployed in Supabase
        if data.get("assigned_team_id"):
            supabase.table("rescue_teams").update({
                "status": "Deployed",
                "assigned_incident_id": data.get("incident_id"),
            }).eq("id", data.get("assigned_team_id")).execute()
            
        clear_cache()
        logger.info(f"Dispatched mission {data['id']} to team {data.get('assigned_team_id')}")
        return cast(Dict[str, Any], res.data[0])
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Supabase mission create error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


def update_mission_status(mission_id: str, new_status: str) -> Dict[str, Any]:
    """Update mission progress status (Pending, In Progress, Completed, Aborted)."""
    supabase = require_supabase()
    try:
        res = supabase.table("missions").update({"status": new_status}).eq("id", mission_id).execute()
        if not res.data:
            raise HTTPException(status_code=404, detail=f"Mission {mission_id} not found")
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
    data = {k: v for k, v in payload.model_dump(by_alias=True).items() if v is not None}
    try:
        res = supabase.table("missions").update(data).eq("id", mission_id).execute()
        if not res.data:
            raise HTTPException(status_code=404, detail=f"Mission {mission_id} not found")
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
    try:
        supabase.table("missions").delete().eq("id", mission_id).execute()
        clear_cache()
        logger.info(f"Deleted mission {mission_id}")
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Supabase mission delete error: {e}")
        raise HTTPException(status_code=500, detail=str(e))
