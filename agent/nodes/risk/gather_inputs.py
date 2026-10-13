"""Risk node 1: ``gather_inputs`` (deterministic, no LLM).

Reads the seven scoring inputs from ``state['scoring_inputs']``, validates each
against its documented accepted range, and substitutes a **documented default**
for any input that is missing or out of range. Each substitution is recorded in
``state['substitutions']`` naming the attribute and the applied default so the
assessment output can explain exactly what was defaulted (Req 2.7).

The cleaned, in-range inputs are written back to ``state['scoring_inputs']`` so
that the downstream deterministic nodes (``compute_priority``,
``compute_confidence``, ``project_impact``) operate only on validated values.

Pure code: no network, no LLM. Identical inputs always yield identical cleaned
outputs and identical substitution messages (Req 11.2, 11.3).
"""

from __future__ import annotations

from agent.state.risk_state import RiskState

# ---------------------------------------------------------------------------
# Documented accepted ranges and defaults for the 7 scoring inputs.
# ---------------------------------------------------------------------------

# Categorical severity levels (case-insensitive). Default: "Medium".
SEVERITY_LEVELS: tuple[str, ...] = ("Critical", "High", "Medium", "Low")
DEFAULT_SEVERITY = "Medium"

# Categorical urgency levels (case-insensitive). Default: "Medium".
URGENCY_LEVELS: tuple[str, ...] = ("Critical", "High", "Medium", "Low")
DEFAULT_URGENCY = "Medium"

# affected_population: int >= 0. Default: 0.
DEFAULT_AFFECTED_POPULATION = 0

# accessibility_score: int in [0, 100] (higher = easier to reach).
# Default: 50 (neutral / unknown accessibility).
ACCESSIBILITY_MIN = 0
ACCESSIBILITY_MAX = 100
DEFAULT_ACCESSIBILITY_SCORE = 50

# Categorical infrastructure_damage (case-insensitive). Default: "Minor".
INFRASTRUCTURE_LEVELS: tuple[str, ...] = ("Severe", "Moderate", "Minor", "None")
DEFAULT_INFRASTRUCTURE_DAMAGE = "Minor"

# weather_condition: free text / severity hint. Default: "Unknown".
DEFAULT_WEATHER_CONDITION = "Unknown"

# casualties_count: int >= 0. Default: 0.
DEFAULT_CASUALTIES_COUNT = 0


def _canonical_category(
    value: object, levels: tuple[str, ...]
) -> str | None:
    """Return the canonical level matching ``value`` case-insensitively.

    Returns ``None`` when ``value`` is not one of ``levels`` (missing or out of
    range), signalling the caller to substitute the documented default.
    """
    if not isinstance(value, str):
        return None
    needle = value.strip().lower()
    for level in levels:
        if level.lower() == needle:
            return level
    return None


def _coerce_non_negative_int(value: object) -> int | None:
    """Coerce ``value`` to a non-negative int, else ``None``.

    Accepts ints and floats/strings that represent whole, non-negative numbers.
    Booleans are rejected (``True``/``False`` are not valid counts).
    """
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if value >= 0 else None
    if isinstance(value, float):
        if value < 0 or value != int(value):
            return None
        return int(value)
    if isinstance(value, str):
        try:
            parsed = int(value.strip())
        except (ValueError, TypeError):
            return None
        return parsed if parsed >= 0 else None
    return None


def gather_inputs(state: RiskState) -> RiskState:
    """Validate and default the 7 scoring inputs; record substitutions.

    For every input that is missing or outside its documented accepted range,
    the documented default is substituted and a message naming the attribute
    and the applied default is appended to ``state['substitutions']``.

    Args:
        state: Risk state carrying ``scoring_inputs`` (and optionally an existing
            ``substitutions`` list).

    Returns:
        The same ``state`` with cleaned ``scoring_inputs`` and an updated
        ``substitutions`` list.
    """
    raw = state.get("scoring_inputs") or {}
    substitutions: list[str] = list(state.get("substitutions") or [])

    def _record(attribute: str, default: object) -> None:
        substitutions.append(
            f"{attribute}: substituted documented default {default!r}"
        )

    # --- severity (categorical) ---
    severity = _canonical_category(raw.get("severity"), SEVERITY_LEVELS)
    if severity is None:
        severity = DEFAULT_SEVERITY
        _record("severity", DEFAULT_SEVERITY)

    # --- urgency (categorical) ---
    urgency = _canonical_category(raw.get("urgency"), URGENCY_LEVELS)
    if urgency is None:
        urgency = DEFAULT_URGENCY
        _record("urgency", DEFAULT_URGENCY)

    # --- affected_population (int >= 0) ---
    affected_population = _coerce_non_negative_int(raw.get("affected_population"))
    if affected_population is None:
        affected_population = DEFAULT_AFFECTED_POPULATION
        _record("affected_population", DEFAULT_AFFECTED_POPULATION)

    # --- accessibility_score (int in [0, 100]) ---
    accessibility_score = _coerce_non_negative_int(raw.get("accessibility_score"))
    if accessibility_score is None or not (
        ACCESSIBILITY_MIN <= accessibility_score <= ACCESSIBILITY_MAX
    ):
        accessibility_score = DEFAULT_ACCESSIBILITY_SCORE
        _record("accessibility_score", DEFAULT_ACCESSIBILITY_SCORE)

    # --- infrastructure_damage (categorical) ---
    infrastructure_damage = _canonical_category(
        raw.get("infrastructure_damage"), INFRASTRUCTURE_LEVELS
    )
    if infrastructure_damage is None:
        infrastructure_damage = DEFAULT_INFRASTRUCTURE_DAMAGE
        _record("infrastructure_damage", DEFAULT_INFRASTRUCTURE_DAMAGE)

    # --- weather_condition (free text, must be a non-empty string) ---
    weather_raw = raw.get("weather_condition")
    if isinstance(weather_raw, str) and weather_raw.strip():
        weather_condition = weather_raw.strip()
    else:
        weather_condition = DEFAULT_WEATHER_CONDITION
        _record("weather_condition", DEFAULT_WEATHER_CONDITION)

    # --- casualties_count (int >= 0) ---
    casualties_count = _coerce_non_negative_int(raw.get("casualties_count"))
    if casualties_count is None:
        casualties_count = DEFAULT_CASUALTIES_COUNT
        _record("casualties_count", DEFAULT_CASUALTIES_COUNT)

    # Write cleaned inputs back; preserve any extra context keys already present
    # (e.g. district/hazard used by project_impact) that are not scoring inputs.
    cleaned = dict(raw)
    cleaned.update(
        {
            "severity": severity,
            "urgency": urgency,
            "affected_population": affected_population,
            "accessibility_score": accessibility_score,
            "infrastructure_damage": infrastructure_damage,
            "weather_condition": weather_condition,
            "casualties_count": casualties_count,
        }
    )

    state["scoring_inputs"] = cleaned
    state["substitutions"] = substitutions
    return state


__all__ = ["gather_inputs"]
