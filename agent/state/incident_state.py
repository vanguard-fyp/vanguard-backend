"""Incident-context agent state (Req 10)."""

from typing import Any

from agent.state.common_state import CommonState


class IncidentState(CommonState, total=False):
    """State for the incident intake / triage agent."""

    raw_input: dict[str, Any]
    source: str
    # Acting user (name snapshotted into incident_logs by persist); None → "AI Agent".
    user: dict[str, Any] | None
    # Existing incident id for an UPDATE; set by persist after a new INSERT.
    incident_id: str | None
    disaster_type_id: str | None
    location: dict[str, Any] | None  # state / district / lat / lng
    severity: str | None
    ai_priority_score: float | None
    media_authenticity: float | None
    summary: str | None
    status: str

    # Prediction path (Req 1.11): payload for a new AI-predicted incident.
    predicted_incident: dict[str, Any] | None

    # Scoped-insight path (Req 1.12, 1.13): candidate incidents + requested
    # scope in, pre-filtered incidents out (set before any LLM insight call).
    insight_incidents: list[dict[str, Any]]
    insight_scope: dict[str, Any] | None
    scoped_incidents: list[dict[str, Any]]
