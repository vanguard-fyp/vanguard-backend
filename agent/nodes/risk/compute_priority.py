"""Risk node 2: ``compute_priority`` (deterministic, no LLM).

Computes an integer ``Priority_Score`` in ``[0, 100]`` from the seven cleaned
scoring inputs using a documented, fixed-weight linear model. Because every term
is a pure function of the inputs, identical inputs always produce an identical
score (Req 2.1, 2.2, 11.2, 11.3). No part of the calculation is delegated to an
LLM.

Scoring model
=============
Each of the seven inputs is first mapped to a sub-score in ``[0.0, 1.0]`` (its
"factor"), then combined with fixed weights that sum to ``1.0``. The weighted
sum is scaled to ``[0, 100]`` and rounded to the nearest integer, then clamped.

Factor derivation
-----------------
* ``severity`` (categorical) -> Critical=1.00, High=0.75, Medium=0.50, Low=0.25
* ``urgency`` (categorical)  -> Critical=1.00, High=0.75, Medium=0.50, Low=0.25
* ``infrastructure_damage``  -> Severe=1.00, Moderate=0.66, Minor=0.33, None=0.00
* ``affected_population``    -> log10(1 + n) / log10(1 + CAP_POP), CAP_POP = 1_000_000
* ``casualties_count``       -> log10(1 + n) / log10(1 + CAP_CAS), CAP_CAS = 500
  Both are log-scaled (saturating at the cap): impact grows with order of
  magnitude, so 100 -> 1,000 -> 10,000 people are evenly spaced. A linear
  scale made any realistic district-level event (e.g. 34,500 people = 0.03)
  contribute almost nothing to the score.
* ``accessibility_score``    -> inverse factor: (100 - accessibility_score)/100.
  Higher accessibility (easier to reach) *lowers* priority, so the factor is
  inverted — a hard-to-reach incident (low accessibility) raises priority.
* ``weather_condition`` (free text / severity hint) -> keyword match against a
  documented severity table in ``[0.0, 1.0]``; unknown text -> 0.50 (neutral)

Weights (sum = 1.00)
--------------------
* severity               0.25
* urgency                0.20
* casualties             0.20
* affected_population     0.15
* infrastructure_damage  0.10
* accessibility (inverse) 0.05
* weather                0.05

``Priority_Score = round(100 * sum(weight_i * factor_i))`` clamped to ``[0, 100]``.
"""

from __future__ import annotations

import math

from agent.state.risk_state import RiskState

# --- categorical factor tables -------------------------------------------------
_SEVERITY_FACTOR: dict[str, float] = {
    "critical": 1.00,
    "high": 0.75,
    "medium": 0.50,
    "low": 0.25,
}
_URGENCY_FACTOR: dict[str, float] = {
    "critical": 1.00,
    "high": 0.75,
    "medium": 0.50,
    "low": 0.25,
}
_INFRASTRUCTURE_FACTOR: dict[str, float] = {
    "severe": 1.00,
    "moderate": 0.66,
    "minor": 0.33,
    "none": 0.00,
}

# --- weather severity keyword table -------------------------------------------
# Highest-matching keyword wins; unknown free text falls back to NEUTRAL.
_WEATHER_FACTOR: tuple[tuple[str, float], ...] = (
    ("storm", 1.00),
    ("cyclone", 1.00),
    ("typhoon", 1.00),
    ("hurricane", 1.00),
    ("flood", 0.90),
    ("heavy rain", 0.80),
    ("thunder", 0.75),
    ("snow", 0.70),
    ("rain", 0.60),
    ("wind", 0.55),
    ("fog", 0.45),
    ("haze", 0.45),
    ("cloud", 0.35),
    ("clear", 0.10),
    ("calm", 0.10),
)
_WEATHER_NEUTRAL = 0.50

# --- normalisation caps -------------------------------------------------------
CAP_POP = 1_000_000
CAP_CAS = 500

# --- weights (sum = 1.00) -----------------------------------------------------
_W_SEVERITY = 0.25
_W_URGENCY = 0.20
_W_CASUALTIES = 0.20
_W_POPULATION = 0.15
_W_INFRASTRUCTURE = 0.10
_W_ACCESSIBILITY = 0.05
_W_WEATHER = 0.05


def _log_factor(n: int, cap: int) -> float:
    return min(1.0, math.log10(1 + max(0, n)) / math.log10(1 + cap))


def _weather_factor(text: str) -> float:
    """Map free-text weather to a severity factor in ``[0.0, 1.0]``."""
    needle = (text or "").strip().lower()
    for keyword, factor in _WEATHER_FACTOR:
        if keyword in needle:
            return factor
    return _WEATHER_NEUTRAL


def compute_priority(state: RiskState) -> RiskState:
    """Compute the deterministic integer Priority_Score in ``[0, 100]``.

    Assumes ``gather_inputs`` has already validated/defaulted the inputs, but is
    defensive: it still reads via the categorical tables and clamps numeric
    terms so an un-cleaned input never produces an out-of-range score.

    Args:
        state: Risk state carrying cleaned ``scoring_inputs``.

    Returns:
        The same ``state`` with ``priority_score`` set to an int in ``[0, 100]``.
    """
    inputs = state.get("scoring_inputs") or {}

    severity_factor = _SEVERITY_FACTOR.get(
        str(inputs.get("severity", "")).strip().lower(), 0.50
    )
    urgency_factor = _URGENCY_FACTOR.get(
        str(inputs.get("urgency", "")).strip().lower(), 0.50
    )
    infrastructure_factor = _INFRASTRUCTURE_FACTOR.get(
        str(inputs.get("infrastructure_damage", "")).strip().lower(), 0.33
    )

    try:
        affected = max(0, int(inputs.get("affected_population", 0)))
    except (TypeError, ValueError):
        affected = 0
    population_factor = _log_factor(affected, CAP_POP)

    try:
        casualties = max(0, int(inputs.get("casualties_count", 0)))
    except (TypeError, ValueError):
        casualties = 0
    casualties_factor = _log_factor(casualties, CAP_CAS)

    try:
        accessibility = int(inputs.get("accessibility_score", 50))
    except (TypeError, ValueError):
        accessibility = 50
    accessibility = min(100, max(0, accessibility))
    # Inverse factor: easier access (high score) => lower priority contribution.
    accessibility_factor = (100 - accessibility) / 100

    weather_factor = _weather_factor(str(inputs.get("weather_condition", "")))

    weighted = (
        _W_SEVERITY * severity_factor
        + _W_URGENCY * urgency_factor
        + _W_CASUALTIES * casualties_factor
        + _W_POPULATION * population_factor
        + _W_INFRASTRUCTURE * infrastructure_factor
        + _W_ACCESSIBILITY * accessibility_factor
        + _W_WEATHER * weather_factor
    )

    score = round(100 * weighted)
    state["priority_score"] = min(100, max(0, int(score)))
    # Per-factor breakdown (0-1 rating, weight, points out of 100) for explanation
    # and the console's factor chart. points sum to the score (before rounding).
    rows = (
        ("severity", "Severity", inputs.get("severity"), severity_factor, _W_SEVERITY),
        ("urgency", "Urgency", inputs.get("urgency"), urgency_factor, _W_URGENCY),
        ("casualties", "Casualties", casualties, casualties_factor, _W_CASUALTIES),
        ("population", "Affected population", affected, population_factor, _W_POPULATION),
        ("infrastructure", "Infrastructure damage", inputs.get("infrastructure_damage"), infrastructure_factor, _W_INFRASTRUCTURE),
        ("access", "Access difficulty", accessibility, accessibility_factor, _W_ACCESSIBILITY),
        ("weather", "Weather", inputs.get("weather_condition"), weather_factor, _W_WEATHER),
    )
    state["priority_factors"] = [
        {"key": k, "label": label, "input": value, "factor": round(f, 3), "weight": w, "points": round(100 * w * f, 1)}
        for k, label, value, f, w in rows
    ]
    return state


__all__ = ["compute_priority"]
