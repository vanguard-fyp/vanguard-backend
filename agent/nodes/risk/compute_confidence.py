"""Risk node 3: ``compute_confidence`` (deterministic, no LLM).

Computes an integer ``Confidence_Score`` in ``[0, 100]`` reflecting how complete
and clear the scoring inputs were. The score is a pure function of the number of
substitutions recorded by ``gather_inputs`` and of input clarity, so identical
inputs always produce an identical confidence (Req 2.3, 11.2, 11.3). No part of
the calculation is delegated to an LLM.

Scoring model
=============
Confidence starts at a documented base and is reduced by two documented penalties:

1. **Completeness penalty** — each substituted input (missing or out of range)
   signals a defaulted, less-trustworthy value. There are seven scoring inputs,
   so each substitution removes ``COMPLETENESS_WEIGHT / 7`` of the available
   completeness points.

2. **Clarity penalty** — even when present, a vague/unknown input lowers
   confidence. We treat a ``weather_condition`` of ``"Unknown"`` and a neutral
   ``accessibility_score`` of exactly 50 (our documented "unknown" default) as
   low-clarity signals and apply a small fixed penalty for each.

``Confidence_Score`` is rounded to the nearest integer and clamped to ``[0, 100]``.
"""

from __future__ import annotations

from agent.state.risk_state import RiskState

# Total number of scoring inputs that can be substituted.
_TOTAL_INPUTS = 7

# Documented base confidence when all inputs are present and clear.
_BASE_CONFIDENCE = 100.0

# Points available to the completeness dimension; spread across the 7 inputs.
_COMPLETENESS_WEIGHT = 70.0

# Fixed clarity penalties for low-information (but present) values.
_CLARITY_PENALTY_WEATHER_UNKNOWN = 5.0
_CLARITY_PENALTY_ACCESSIBILITY_NEUTRAL = 5.0


def compute_confidence(state: RiskState) -> RiskState:
    """Compute the deterministic integer Confidence_Score in ``[0, 100]``.

    Args:
        state: Risk state carrying ``scoring_inputs`` and ``substitutions``.

    Returns:
        The same ``state`` with ``confidence_score`` set to an int in
        ``[0, 100]``.
    """
    substitutions = state.get("substitutions") or []
    inputs = state.get("scoring_inputs") or {}

    # Count distinct substituted attributes (defensive against duplicates), but
    # never exceed the number of scoring inputs.
    substituted_attrs = {
        msg.split(":", 1)[0].strip() for msg in substitutions if isinstance(msg, str)
    }
    num_substitutions = min(len(substituted_attrs), _TOTAL_INPUTS)

    completeness_penalty = _COMPLETENESS_WEIGHT * (num_substitutions / _TOTAL_INPUTS)

    clarity_penalty = 0.0
    weather = str(inputs.get("weather_condition", "")).strip().lower()
    if weather == "unknown":
        clarity_penalty += _CLARITY_PENALTY_WEATHER_UNKNOWN
    try:
        accessibility = int(inputs.get("accessibility_score", 50))
    except (TypeError, ValueError):
        accessibility = 50
    if accessibility == 50:
        clarity_penalty += _CLARITY_PENALTY_ACCESSIBILITY_NEUTRAL

    score = round(_BASE_CONFIDENCE - completeness_penalty - clarity_penalty)
    state["confidence_score"] = min(100, max(0, int(score)))
    return state


__all__ = ["compute_confidence"]
