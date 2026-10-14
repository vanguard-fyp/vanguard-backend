"""Evacuation node 5: ``assess_safety`` (LLM for reasoning; code for everything else).

Determines the chosen route's ``safety_level`` ∈ {Safe, Caution, Avoid}. This is
the only evacuation node that uses the LLM, and it uses it solely to *reason*
about qualitative safety — never to compute distance or ETA (those are fixed in
code by ``compute_metrics``, Req 6.4).

Resilience (Req 6.3 spirit, Req 13.1):

- The LLM is imported lazily inside the node so this module imports with no
  Gemini API key and no network access (keeping the graph importable/testable
  offline).
- On any LLM failure — or an unparseable / out-of-vocabulary answer — a
  deterministic fallback classifies safety from the route metrics (distance and
  the destination's spare capacity). The pipeline therefore always yields a
  valid ``safety_level`` and never raises into the graph.

Short-circuits when the request was marked no-route upstream, or when there is
no route to assess (``safety_level`` is left unset / ``None``).
"""

from __future__ import annotations

from typing import Any

from app.core.logger import logger
from agent.state.evacuation_state import EvacuationState

_VALID_LEVELS = ("Safe", "Caution", "Avoid")

# Deterministic-fallback distance thresholds (km).
_SAFE_MAX_KM = 10.0
_CAUTION_MAX_KM = 25.0


def _route_hazard_zones(state: EvacuationState) -> list[str]:
    """Hazard zones the chosen route crosses (computed by ``rank_options``)."""
    dest_id = str((state.get("route") or {}).get("destination_poi_id"))
    for opt in state.get("options") or []:
        if str(opt.get("destination_ref")) == dest_id:
            return [str(z) for z in opt.get("hazard_zones") or []]
    return []


def _fallback_safety_level(state: EvacuationState) -> str:
    """Classify safety deterministically from distance and spare capacity.

    Used whenever the LLM is unavailable or returns an unusable answer. Pure
    code: identical inputs yield the same level.

    - Larger distances are less safe (longer exposure en route).
    - A destination already at or over capacity is downgraded to ``Avoid``.
    """
    route_data = state.get("route") or {}
    distance = state.get("distance_km")

    # No usable distance → be conservative.
    if not isinstance(distance, (int, float)) or isinstance(distance, bool):
        return "Caution"

    # Destination capacity, if the POI carried it onto the route, nudges the
    # classification: a full destination is never "Safe".
    full = _destination_is_full(route_data)
    # A route through an active hazard zone is never "Safe".
    crosses_hazard = bool(_route_hazard_zones(state))

    if distance <= _SAFE_MAX_KM:
        return "Caution" if full or crosses_hazard else "Safe"
    if distance <= _CAUTION_MAX_KM:
        return "Avoid" if full else "Caution"
    return "Avoid"


def _destination_is_full(route_data: dict[str, Any]) -> bool:
    """Whether the route's destination has no spare capacity (best-effort)."""
    current = route_data.get("capacity_current")
    maximum = route_data.get("capacity_max")
    try:
        if current is None or maximum is None:
            return False
        return int(current) >= int(maximum)
    except (TypeError, ValueError):
        return False


def _normalise_level(text: str) -> str | None:
    """Map free-form model text to a valid safety level, or ``None``."""
    lowered = (text or "").strip().lower()
    if not lowered:
        return None
    for level in _VALID_LEVELS:
        if level.lower() in lowered:
            return level
    return None


def _build_prompt(state: EvacuationState) -> str:
    """Build the safety-assessment prompt from the chosen route's metrics."""
    route_data = state.get("route") or {}
    name = route_data.get("destination_name") or "the destination"
    distance = state.get("distance_km")
    eta = state.get("eta_minutes")
    zones = ", ".join(_route_hazard_zones(state)) or "none"
    return (
        "You are assessing the safety of a single evacuation route for a "
        "disaster-response system. Classify the route into exactly one of: "
        "Safe, Caution, Avoid.\n\n"
        f"Destination: {name}\n"
        f"Route distance (km): {distance}\n"
        f"Estimated travel time (minutes): {eta}\n"
        f"Active hazard zones the route passes through: {zones}\n\n"
        "Consider route length and travel time (longer routes expose evacuees "
        "to more risk). A route through an active hazard zone must not be Safe. "
        "Respond with only one word: Safe, Caution, or Avoid."
    )


def assess_safety(state: EvacuationState) -> EvacuationState:
    """Set ``state['safety_level']`` ∈ {Safe, Caution, Avoid} for the route.

    Uses the LLM for the qualitative judgement with a deterministic fallback on
    any failure. No-ops when the request was marked no-route upstream or there
    is no route to assess.

    Args:
        state: Evacuation state carrying the chosen ``route`` and its metrics.

    Returns:
        The same ``state`` with ``safety_level`` set to a valid level.
    """
    if _blocked(state):
        return state

    if not isinstance(state.get("route"), dict):
        return state

    # rank_options already ran the full per-option safety check (hazard zones
    # crossed and their severity, distance to the nearest zone, capacity, trip
    # length). Reuse it so the chosen route and its alternatives are judged
    # the same way.
    dest_id = str((state.get("route") or {}).get("destination_poi_id"))
    for opt in state.get("options") or []:
        if str(opt.get("destination_ref")) == dest_id and opt.get("safety_level") in _VALID_LEVELS:
            state["safety_level"] = opt["safety_level"]
            return state

    level: str | None = None
    try:
        # Lazy import so this module imports without a Gemini key / network.
        from agent.models.llm import generate_text

        answer = generate_text(_build_prompt(state))
        level = _normalise_level(answer)
        if level is None:
            logger.warning(
                "evacuation.assess_safety: LLM returned unusable safety text "
                "(%r); using deterministic fallback.",
                answer,
            )
    except Exception as exc:  # noqa: BLE001 - degrade gracefully, never raise
        logger.warning(
            "evacuation.assess_safety: LLM assessment failed (%s); using "
            "deterministic fallback.",
            exc,
        )
        level = None

    if level is None:
        level = _fallback_safety_level(state)
    elif level == "Safe" and _route_hazard_zones(state):
        level = "Caution"  # hard rule: never label a hazard-crossing route Safe

    state["safety_level"] = level
    return state


def _blocked(state: EvacuationState) -> bool:
    """Whether an upstream guard disabled routing for this request."""
    return bool(state.get("no_route")) or bool(state.get("error"))


__all__ = ["assess_safety"]
