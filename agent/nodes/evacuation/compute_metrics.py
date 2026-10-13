"""Evacuation node 4: ``compute_metrics`` (deterministic, no LLM).

Derives the final route distance (km) and ETA (minutes) **in application code**
from the raw OSRM route data carried on ``state['route']`` (Req 6.4). The LLM is
never consulted for either number.

- ``distance_km`` is the OSRM route distance as a non-negative ``float``.
- ``eta_minutes`` is the OSRM route duration rounded to the nearest whole
  minute as a non-negative ``int`` (an ETA under 30 s rounds up to 1 minute so a
  reachable route never reports a 0-minute ETA).

Short-circuits when the request was marked no-route upstream, or when there is
no route to measure.

Pure code: no network, no LLM. Identical inputs yield identical output.
"""

from __future__ import annotations

import math
from typing import Any

from agent.state.evacuation_state import EvacuationState


def _as_float(value: Any) -> float | None:
    """Coerce a numeric value to float, rejecting bools and non-numeric values."""
    if value is None or isinstance(value, bool):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def compute_metrics(state: EvacuationState) -> EvacuationState:
    """Set ``distance_km`` (float) and ``eta_minutes`` (int) from OSRM (Req 6.4).

    No-ops when the request was marked no-route upstream or there is no route.

    Args:
        state: Evacuation state whose ``route`` carries ``osrm_distance_km`` and
            ``osrm_duration_min`` (produced by the ``route`` node from OSRM).

    Returns:
        The same ``state`` with ``distance_km`` and ``eta_minutes`` populated
        from the OSRM route data.
    """
    if _blocked(state):
        return state

    route_data = state.get("route")
    if not isinstance(route_data, dict):
        return state

    distance_km = _as_float(route_data.get("osrm_distance_km"))
    duration_min = _as_float(route_data.get("osrm_duration_min"))
    if distance_km is None or duration_min is None:
        return state

    # Distance: non-negative float, straight from OSRM.
    state["distance_km"] = abs(distance_km)

    # ETA: non-negative int minutes. Round to nearest minute, but never report
    # 0 minutes for a route that actually has positive travel duration.
    eta = int(math.ceil(duration_min)) if 0 < duration_min < 1 else round(duration_min)
    state["eta_minutes"] = max(0, int(eta))
    return state


def _blocked(state: EvacuationState) -> bool:
    """Whether an upstream guard disabled routing for this request."""
    return bool(state.get("no_route")) or bool(state.get("error"))


__all__ = ["compute_metrics"]
