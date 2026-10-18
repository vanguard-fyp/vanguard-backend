"""Risk node 4: ``project_impact`` (deterministic, no LLM).

Projects the affected-population impact as a non-negative integer by delegating
to the pure-code ``population.estimate_affected`` tool (Req 2.4). The three tool
arguments are derived deterministically from the scoring inputs and any incident
context carried on the state:

* ``district``  — from ``scoring_inputs['district']`` or an ``incident_context``
  mapping on the state; falls back to an empty string (the tool then uses its
  own documented default base population).
* ``hazard``    — from ``scoring_inputs['hazard']`` / ``['disaster_type']`` or the
  incident context; falls back to an empty string (tool uses its default
  multiplier).
* ``intensity`` — mapped in code from the categorical ``severity`` to a value in
  ``[0.0, 1.0]`` (Critical=1.00, High=0.75, Medium=0.50, Low=0.25, else 0.50).

The tool already clamps and floors its result, but we defensively coerce to a
non-negative int. No network, no LLM — identical inputs yield an identical
projection (Req 11.2, 11.3).
"""

from __future__ import annotations

from typing import Any

from agent.state.risk_state import RiskState
from agent.tools import population

# Map categorical severity to a hazard intensity in [0.0, 1.0].
_SEVERITY_INTENSITY: dict[str, float] = {
    "critical": 1.00,
    "high": 0.75,
    "medium": 0.50,
    "low": 0.25,
}
_DEFAULT_INTENSITY = 0.50


def _first_str(*values: object) -> str:
    """Return the first non-empty string among ``values``, else ''."""
    for value in values:
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def project_impact(state: RiskState) -> RiskState:
    """Compute a non-negative projected affected-population integer.

    Args:
        state: Risk state carrying ``scoring_inputs`` and, optionally, an
            ``incident_context`` mapping with ``district``/``hazard`` hints.

    Returns:
        The same ``state`` with ``projection`` set to a non-negative int.
    """
    inputs = state.get("scoring_inputs") or {}
    context = state.get("incident_context") or {}
    if not isinstance(context, dict):
        context = dict[str, Any]()

    district = _first_str(
        inputs.get("district"), context.get("district"), context.get("state")
    )
    hazard = _first_str(
        inputs.get("hazard"),
        inputs.get("disaster_type"),
        context.get("hazard"),
        context.get("disaster_type"),
    )

    severity = str(inputs.get("severity", "")).strip().lower()
    intensity = _SEVERITY_INTENSITY.get(severity, _DEFAULT_INTENSITY)

    estimate = population.estimate_affected(district, hazard, intensity)
    state["projection"] = max(0, int(estimate))
    return state


__all__ = ["project_impact"]
