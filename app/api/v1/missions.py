from typing import List
from fastapi import APIRouter, status

from app.models.mission import (
    MissionCreate,
    MissionResponse,
    MissionUpdate,
    RescueTeamCreate,
    RescueTeamResponse,
    RescueTeamUpdate,
)
from app.services import mission_service

router = APIRouter(prefix="/missions", tags=["Rescue Operations & Team Deployment"])


# ─── Rescue Teams ─────────────────────────────────────────────────────────────

@router.get("/teams", response_model=List[RescueTeamResponse])
def list_rescue_teams() -> List[RescueTeamResponse]:
    """Retrieve all SAR and disaster relief squads across SMART, BOMBA, APM, PDRM, and ATM."""
    teams = mission_service.list_rescue_teams()
    return [RescueTeamResponse.model_validate(team) for team in teams]


@router.post("/teams", response_model=RescueTeamResponse, status_code=status.HTTP_201_CREATED)
def create_rescue_team(payload: RescueTeamCreate) -> RescueTeamResponse:
    """Register a new Search and Rescue (SAR) or emergency team."""
    created = mission_service.create_rescue_team(payload)
    return RescueTeamResponse.model_validate(created)


@router.patch("/teams/{team_id}", response_model=RescueTeamResponse)
def update_rescue_team(team_id: str, payload: RescueTeamUpdate) -> RescueTeamResponse:
    """Update rescue team status, location, or assigned incident."""
    updated = mission_service.update_rescue_team(team_id, payload)
    return RescueTeamResponse.model_validate(updated)


@router.delete("/teams/{team_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_rescue_team(team_id: str) -> None:
    """De-register a rescue team."""
    mission_service.delete_rescue_team(team_id)
    return None


# ─── Missions ─────────────────────────────────────────────────────────────────

@router.put("/{mission_id}/assignments", status_code=status.HTTP_200_OK)
def reset_mission_assignments(mission_id: str, body: dict) -> dict:
    """
    Clear all existing team assignments for a mission and replace them with the
    provided team_ids list. Use this to fix missions that have wrong assignments
    or to re-assign teams without re-creating the mission.

    Body: { "team_ids": ["<uuid>", ...] }
    """
    from fastapi import HTTPException as _HTTPException
    team_ids: list = body.get("team_ids", [])
    if not isinstance(team_ids, list):
        raise _HTTPException(status_code=422, detail="team_ids must be a list of team UUID strings")
    return mission_service.reset_mission_assignments(mission_id, team_ids)


@router.get("", response_model=List[MissionResponse])
def list_missions() -> List[MissionResponse]:
    """Retrieve active and completed tactical disaster rescue missions."""
    missions = mission_service.list_missions()
    return [MissionResponse.model_validate(m) for m in missions]


@router.post("", response_model=MissionResponse, status_code=status.HTTP_201_CREATED)
def create_mission(payload: MissionCreate) -> MissionResponse:
    """Dispatch a new rescue mission and mark the assigned team as Deployed."""
    created = mission_service.create_mission(payload)
    return MissionResponse.model_validate(created)


@router.patch("/{mission_id}/status", response_model=MissionResponse)
def update_mission_status(mission_id: str, new_status: str) -> MissionResponse:
    """Update mission progress status (Pending, In Progress, Completed, Aborted)."""
    updated = mission_service.update_mission_status(mission_id, new_status)
    return MissionResponse.model_validate(updated)


@router.patch("/{mission_id}", response_model=MissionResponse)
def update_mission(mission_id: str, payload: MissionUpdate) -> MissionResponse:
    """Update details or status of a tactical mission."""
    updated = mission_service.update_mission(mission_id, payload)
    return MissionResponse.model_validate(updated)


@router.delete("/{mission_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_mission(mission_id: str) -> None:
    """Abort or delete a mission."""
    mission_service.delete_mission(mission_id)
    return None


# ─── AI Recommendations ───────────────────────────────────────────────────────

@router.get("/team/{team_id}/recommendation")
def get_team_recommendation(team_id: str) -> dict:
    """
    Return the latest active AI recommendation for a rescue team.
    Auto-generates a new one if none exists.
    Architecture supports future streaming (stream_status + is_streaming fields).
    """
    return mission_service.get_team_recommendation(team_id)


@router.post("/team/{team_id}/recommendation/generate", status_code=status.HTTP_201_CREATED)
def generate_team_recommendation(team_id: str) -> dict:
    """
    Force-regenerate an AI recommendation for a rescue team.
    Deactivates all previous recommendations and creates a fresh one.
    """
    return mission_service.generate_team_recommendation(team_id)
