"""Risk-scoring agent state (Req 10)."""

from typing import Any

from agent.state.common_state import CommonState


class RiskState(CommonState, total=False):
    """State for the deterministic risk / priority scoring agent."""

    scoring_inputs: dict[str, Any]
    incident_context: dict[str, Any]
    substitutions: list[str]
    priority_score: int | None
    priority_factors: list[dict[str, Any]]
    confidence_score: int | None
    projection: int | None
    persistence_failed: bool
