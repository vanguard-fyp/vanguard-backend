"""Rescue-team recommendation agent state (Req 10).

Every field a node writes MUST be declared here: LangGraph merges only the keys
present in the state schema back into the running state, so an undeclared key
set by a node (e.g. ``no_suitable_team``) would be silently dropped from the
final state returned by ``graph.invoke``.
"""

from typing import Any

from agent.state.common_state import CommonState


class RescueState(CommonState, total=False):
    """State for the rescue-team ranking / recommendation agent."""

    incident: dict[str, Any]
    candidates: list[dict[str, Any]]
    ranked: list[dict[str, Any]]
    excluded: list[dict[str, Any]]
    recommended_team_id: str | None
    recommended_personnel: int | None

    # Set by calc_distance when the incident coordinates are invalid (Req 3.7).
    coordinate_error: str

    # Set by recommend_team (Req 3.11, 3.12).
    recommended_team: dict[str, Any] | None
    no_suitable_team: bool

    # Set by draft_mission (LLM text; personnel computed in code — Req 3.6).
    mission_title: str
    mission_objective: str

    # Set by build_recommendation (Req 3.10, 13.3). ``recommendation`` holds an
    # ``AdvisoryRecommendation``; typed as Any here to avoid a models import.
    recommendation: Any
