"""Rescue node 9: ``build_recommendation`` (advisory output, no DB write, no dispatch).

Builds the validated rescue **recommendation** for the picked team and carries
it on the state for the caller. Nothing is written to the database here: the
canonical persisted rescue advice is the ``rescue_recommendation`` block of the
incident assessment (``incident_assessments``), written by the intelligence
pipeline. Dispatch is an irreversible side effect gated by a recorded human
approval (Req 3.13) and happens only through ``POST /missions``.

Record construction
===================
A validated :class:`~agent.models.schemas.AdvisoryRecommendation` is built with:

- ``entity_type='team'`` and ``entity_id`` = the recommended team id.
- ``action_text`` = the drafted mission title (concise action label).
- ``rationale`` = a non-empty explanation (the drafted objective, or a
  deterministic fallback) — the schema enforces ``min_length=1``.
- ``confidence`` = an **int 0-100 derived in code** from the team's ranking
  ``composite_score`` (which lies in ``[0, 1]``) by ``round(score * 100)`` and
  clamping to ``[0, 100]``. No LLM is involved.
- ``risk_level`` = mapped **in code** from the incident severity/priority onto
  the ``Low/Medium/High/Critical`` enum (default ``Medium``).
- ``model_used`` = the configured default model name
  (``agent_settings.GEMINI_MODEL_DEFAULT``) — never hard-coded here.

The node never raises into the graph: an invalid record is logged and recorded
in ``errors``.
"""

from __future__ import annotations

from typing import Any

from app.core.logger import logger
from agent.config.settings import agent_settings
from agent.models.schemas import AdvisoryRecommendation
from agent.state.rescue_state import RescueState

# Incident severity / priority label → risk_level enum.
_RISK_LEVELS = {
    "critical": "Critical",
    "high": "High",
    "medium": "Medium",
    "low": "Low",
}


def _record_error(state: RescueState, message: str) -> None:
    """Append ``message`` to ``state['errors']`` (creating the list if needed)."""
    errors = list(state.get("errors") or [])
    errors.append(message)
    state["errors"] = errors


def _confidence_from_score(team: dict[str, Any]) -> int:
    """Derive an int confidence 0-100 from the ranking composite score (code)."""
    score = team.get("composite_score")
    if isinstance(score, (int, float)) and not isinstance(score, bool):
        return max(0, min(100, round(float(score) * 100)))
    return 0


def _risk_level_from_incident(incident: dict[str, Any]) -> str:
    """Map incident severity/priority onto the risk_level enum (code, default Medium)."""
    label = incident.get("severity", incident.get("priority"))
    if isinstance(label, str):
        return _RISK_LEVELS.get(label.strip().lower(), "Medium")
    # Numeric priority score (0-100) → coarse buckets.
    score = incident.get("priority_score", incident.get("ai_priority_score"))
    if isinstance(score, (int, float)) and not isinstance(score, bool):
        value = float(score)
        if value >= 80:
            return "Critical"
        if value >= 60:
            return "High"
        if value >= 30:
            return "Medium"
        return "Low"
    return "Medium"


def _build_record(state: RescueState, team: dict[str, Any]) -> AdvisoryRecommendation:
    """Build the validated recommendation record (raises on invalid shape)."""
    incident = state.get("incident") or {}

    action_text = state.get("mission_title") or "Dispatch recommended rescue team"
    rationale = (
        state.get("mission_objective")
        or "Recommended as the best-ranked available team for the incident."
    )

    return AdvisoryRecommendation(
        entity_type="team",
        entity_id=str(team.get("id")),
        action_text=str(action_text),
        rationale=str(rationale),
        confidence=_confidence_from_score(team),
        risk_level=_risk_level_from_incident(incident),  # type: ignore[arg-type]
        model_used=agent_settings.GEMINI_MODEL_DEFAULT,
    )


def build_recommendation(state: RescueState) -> RescueState:
    """Build the advisory team recommendation (no DB write, no dispatch) (Req 3.10, 3.13).

    Args:
        state: Rescue state carrying ``recommended_team`` and ``incident``.

    Returns:
        The same ``state`` with ``recommendation`` set to the validated record
        when a team was recommended.
    """
    team = state.get("recommended_team")
    if not team:
        # Nothing recommended (empty ranking / coordinate error) — nothing to do.
        return state

    try:
        state["recommendation"] = _build_record(state, team)
    except Exception as exc:  # noqa: BLE001 - never raise into the graph
        logger.error("rescue.build_recommendation: invalid recommendation record: %s", exc)
        _record_error(state, f"build_recommendation: invalid recommendation record: {exc}")
    return state


__all__ = ["build_recommendation"]
