from typing import Any, Dict, List, Optional, Union, cast

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.core.security import get_current_user, require_approver, require_permission
from app.models.common.common import DEFAULT_PAGE_LIMIT, MAX_PAGE_LIMIT, Page
from app.models.mission import (
    AddTeamsRequest,
    MissionDispatchRequest,
    MissionResponse,
    MissionUpdate,
    RescueTeamCreate,
    RescueTeamResponse,
    RescueTeamUpdate,
)
from app.services import mission_service
from app.services.mission import dispatch_service

router = APIRouter(prefix="/missions", tags=["Rescue Operations & Team Deployment"])


# ─── Rescue Teams ─────────────────────────────────────────────────────────────

@router.get("/teams", response_model=Union[List[RescueTeamResponse], Page[RescueTeamResponse]])
def list_rescue_teams(
    paginated: bool = Query(False),
    limit: int = Query(DEFAULT_PAGE_LIMIT, ge=1, le=MAX_PAGE_LIMIT),
    offset: int = Query(0, ge=0),
    current_user: Dict[str, Any] = Depends(get_current_user),
) -> Union[List[RescueTeamResponse], Page[RescueTeamResponse]]:
    """Active squads, each with authoritative capacity (total / committed /
    available personnel, active assignments) derived from its own assignments."""
    teams = [RescueTeamResponse.model_validate(team) for team in mission_service.list_rescue_teams()]
    if paginated:
        from app.services.pagination import slice_page

        window, total = slice_page(teams, limit, offset)
        return Page[RescueTeamResponse](items=window, total=total, limit=limit, offset=offset)
    return teams


@router.post("/teams", response_model=RescueTeamResponse, status_code=status.HTTP_201_CREATED)
def create_rescue_team(
    payload: RescueTeamCreate,
    current_user: Dict[str, Any] = Depends(require_permission("MANAGE_MISSIONS")),
) -> RescueTeamResponse:
    """Register a new Search and Rescue (SAR) or emergency team."""
    created = mission_service.create_rescue_team(payload)
    return RescueTeamResponse.model_validate(created)


@router.patch("/teams/{team_id}", response_model=RescueTeamResponse)
def update_rescue_team(
    team_id: str,
    payload: RescueTeamUpdate,
    current_user: Dict[str, Any] = Depends(require_permission("MANAGE_MISSIONS")),
) -> RescueTeamResponse:
    """Update rescue team roster, location or duty status."""
    updated = mission_service.update_rescue_team(team_id, payload)
    return RescueTeamResponse.model_validate(updated)


@router.delete("/teams/{team_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_rescue_team(
    team_id: str,
    current_user: Dict[str, Any] = Depends(require_permission("MANAGE_MISSIONS")),
) -> None:
    """De-register a rescue team (soft delete)."""
    mission_service.delete_rescue_team(team_id)
    return None


# ─── AI rescue recommendation (advisory) ─────────────────────────────────────

@router.get("/recommendations", response_model=Dict[str, Any])
def get_rescue_recommendation(
    incident_id: str = Query(...),
    current_user: Dict[str, Any] = Depends(require_permission("VIEW_ALL")),
) -> Dict[str, Any]:
    """AI-suggested teams for an incident from its latest persisted assessment,
    re-checked against CURRENT capacity. Advisory only — dispatch needs approval."""
    return mission_service.get_rescue_recommendation(incident_id)


# ─── Missions ─────────────────────────────────────────────────────────────────

@router.put("/{mission_id}/assignments", status_code=status.HTTP_200_OK)
def reset_mission_assignments(
    mission_id: str,
    body: Dict[str, Any],
    current_user: Dict[str, Any] = Depends(require_permission("SYSTEM_ADMIN")),
) -> Dict[str, Any]:
    """ADMIN REPAIR TOOL: replace all assignments of a mission. Ordinary
    operations must use POST /missions/{id}/teams (approval + capacity checks)."""
    team_ids = body.get("team_ids", [])
    if not isinstance(team_ids, list):
        raise HTTPException(status_code=422, detail="team_ids must be a list of team UUID strings")
    return mission_service.reset_mission_assignments(mission_id, cast(List[str], team_ids))


@router.get("", response_model=Union[List[MissionResponse], Page[MissionResponse]])
def list_missions(
    paginated: bool = Query(False),
    status_filter: Optional[str] = Query(None, alias="status"),
    incident_id: Optional[str] = Query(None),
    limit: int = Query(DEFAULT_PAGE_LIMIT, ge=1, le=MAX_PAGE_LIMIT),
    offset: int = Query(0, ge=0),
    current_user: Dict[str, Any] = Depends(get_current_user),
) -> Union[List[MissionResponse], Page[MissionResponse]]:
    """Missions (newest first). ``paginated=true`` returns a server-side page."""
    if paginated:
        rows, total = mission_service.list_missions_page(
            limit=limit, offset=offset, status_filter=status_filter, incident_id=incident_id
        )
        return Page[MissionResponse](
            items=[MissionResponse.model_validate(m) for m in rows], total=total, limit=limit, offset=offset
        )
    return [MissionResponse.model_validate(m) for m in mission_service.list_missions()]


@router.post("", response_model=MissionResponse, status_code=status.HTTP_201_CREATED)
def dispatch_mission(
    payload: MissionDispatchRequest,
    current_user: Dict[str, Any] = Depends(require_approver("DISPATCH_SQUADS")),
) -> MissionResponse:
    """Approve and dispatch a mission with one or more teams, each with its own
    personnel count and selection source (ai | officer).

    The approver is the authenticated user. Capacity and eligibility are
    re-validated inside one database transaction; on any failure nothing is
    committed. Re-sending the same ``idempotency_key`` returns the same mission."""
    result = dispatch_service.dispatch(payload, current_user)
    mission = mission_service.get_mission(str(result["mission_id"]))
    return MissionResponse.model_validate(mission)


@router.post("/{mission_id}/teams", response_model=MissionResponse)
def add_teams_to_mission(
    mission_id: str,
    payload: AddTeamsRequest,
    current_user: Dict[str, Any] = Depends(require_approver("DISPATCH_SQUADS")),
) -> MissionResponse:
    """Approve deployment of ADDITIONAL teams. Existing assignments (and their
    personnel counts) are untouched; each new team gets its own assignment row."""
    existing = mission_service.get_mission(mission_id)
    dispatch_service.add_teams(str(existing["id"]), payload, current_user)
    return MissionResponse.model_validate(mission_service.get_mission(str(existing["id"])))


@router.patch("/{mission_id}/teams/{team_id}/mobilize", response_model=MissionResponse)
def mobilize_team(
    mission_id: str,
    team_id: str,
    current_user: Dict[str, Any] = Depends(require_permission("MANAGE_MISSIONS")),
) -> MissionResponse:
    """Send one team En Route. The mission's other teams are not changed."""
    return MissionResponse.model_validate(mission_service.mobilize_team(mission_id, team_id, current_user=current_user))


@router.patch("/{mission_id}/status", response_model=MissionResponse)
def update_mission_status(
    mission_id: str,
    new_status: str,
    current_user: Dict[str, Any] = Depends(require_permission("MANAGE_MISSIONS")),
) -> MissionResponse:
    """Update mission progress status (Pending, In Progress, Completed, Aborted)."""
    updated = mission_service.update_mission_status(mission_id, new_status, current_user=current_user)
    return MissionResponse.model_validate(updated)


@router.patch("/{mission_id}", response_model=MissionResponse)
def update_mission(
    mission_id: str,
    payload: MissionUpdate,
    current_user: Dict[str, Any] = Depends(require_permission("MANAGE_MISSIONS")),
) -> MissionResponse:
    """Update mission details/status. Team changes are NOT accepted here
    (use POST /missions/{id}/teams), so existing assignments are never rewritten."""
    if payload.team_ids is not None or payload.assigned_team_id is not None:
        raise HTTPException(
            status_code=422,
            detail="Teams cannot be changed via PATCH. Use POST /missions/{id}/teams with approval.",
        )
    updated = mission_service.update_mission(mission_id, payload)
    return MissionResponse.model_validate(updated)


@router.delete("/{mission_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_mission(
    mission_id: str,
    current_user: Dict[str, Any] = Depends(require_permission("MANAGE_MISSIONS")),
) -> None:
    """Delete a mission and release its teams."""
    mission_service.delete_mission(mission_id)
    return None
