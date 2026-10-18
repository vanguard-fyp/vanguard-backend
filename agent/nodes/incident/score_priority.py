"""Incident node 5: ``score_priority`` (deterministic code, NEVER LLM).

Builds the scoring inputs from the incident report and delegates to the
**deterministic** Risk Assessment scorer (``agent.nodes.risk.gather_inputs`` +
``agent.nodes.risk.compute_priority``) to produce an integer priority score. The
score is written to ``state['ai_priority_score']`` and a categorical
``severity`` is derived from it with fixed, documented bands (Req 1.7).

The LLM is **never** consulted for the number — the only imports used here are
the pure-code risk nodes. This module and node are importable and runnable
without any network or API key.
"""

from __future__ import annotations

from typing import Any

from agent.nodes.incident.validate import extract_report_text
from agent.nodes.risk.compute_priority import compute_priority
from agent.nodes.risk.gather_inputs import gather_inputs
from agent.state.incident_state import IncidentState
from agent.state.risk_state import RiskState

__all__ = ["score_priority", "severity_for_score"]

# Documented, fixed severity bands over the [0, 100] priority score (Req 1.7).
# Deterministic: identical score always maps to identical severity.
_SEVERITY_CRITICAL_MIN = 75
_SEVERITY_HIGH_MIN = 50
_SEVERITY_MEDIUM_MIN = 25


def severity_for_score(score: int) -> str:
    """Map an integer priority score in ``[0, 100]`` to a severity label.

    Bands (inclusive lower bounds): Critical ≥ 75, High ≥ 50, Medium ≥ 25,
    otherwise Low. Pure and deterministic.
    """
    if score >= _SEVERITY_CRITICAL_MIN:
        return "Critical"
    if score >= _SEVERITY_HIGH_MIN:
        return "High"
    if score >= _SEVERITY_MEDIUM_MIN:
        return "Medium"
    return "Low"


def _build_scoring_inputs(state: IncidentState) -> dict[str, Any]:
    """Assemble the seven risk scoring inputs from the incident state.

    Pulls any explicitly provided fields from ``raw_input`` (and a severity hint
    the report may already carry); missing/invalid values are left for the risk
    ``gather_inputs`` node to default and record as substitutions.
    """
    raw = state.get("raw_input")
    raw = dict(raw) if isinstance(raw, dict) else {}

    # A free-text weather hint helps the deterministic weather factor; fall back
    # to the report text so storm/flood keywords can still be picked up.
    weather_hint = raw.get("weather_condition") or extract_report_text(
        state.get("raw_input")
    )

    return {
        "severity": raw.get("severity") or state.get("severity"),
        "urgency": raw.get("urgency"),
        "affected_population": raw.get("affected_population"),
        "accessibility_score": raw.get("accessibility_score"),
        "infrastructure_damage": raw.get("infrastructure_damage"),
        "weather_condition": weather_hint,
        "casualties_count": raw.get("casualties_count"),
    }


def score_priority(state: IncidentState) -> IncidentState:
    """Compute ``ai_priority_score`` + ``severity`` deterministically (Req 1.7).

    Skips work if an upstream node rejected the input. Delegates the number to
    the deterministic risk scorer and derives severity from the score with fixed
    bands. No LLM is ever invoked.

    Args:
        state: Incident state carrying ``raw_input`` and optional severity hint.

    Returns:
        The same ``state`` with ``ai_priority_score`` (int) and ``severity`` set.
    """
    if state.get("status") in {"pending", "rejected"}:
        return state

    risk_state: RiskState = {"scoring_inputs": _build_scoring_inputs(state)}
    risk_state = gather_inputs(risk_state)
    risk_state = compute_priority(risk_state)

    score = int(risk_state.get("priority_score") or 0)
    state["ai_priority_score"] = score
    state["severity"] = severity_for_score(score)
    return state
