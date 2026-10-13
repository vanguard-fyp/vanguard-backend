"""Evacuation node 1: ``validate_origin`` (deterministic, no LLM).

Validates the request origin before any destination selection or routing is
attempted. Per Req 6.2 a missing origin, or an origin whose latitude falls
outside ``[-90, 90]`` or whose longitude falls outside ``[-180, 180]``, is
rejected with a structured error and the request produces no route.

The guard here is the single source of truth for origin validity: when it sets
``state['error']`` and marks ``state['no_route'] = True``, every downstream
evacuation node short-circuits (see each node's ``_blocked`` guard), so no
candidate is selected, no OSRM call is made, and no route is persisted.

Pure code: no network, no LLM. Identical inputs yield identical output.
"""

from __future__ import annotations

from typing import Any

from agent.state.evacuation_state import EvacuationState

_LAT_MIN, _LAT_MAX = -90.0, 90.0
_LNG_MIN, _LNG_MAX = -180.0, 180.0


def _coord(value: Any) -> float | None:
    """Coerce a coordinate to float, rejecting bools and non-numeric values."""
    if value is None or isinstance(value, bool):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def validate_origin(state: EvacuationState) -> EvacuationState:
    """Validate ``state['origin']`` latitude/longitude ranges (Req 6.2).

    A valid origin is a mapping with numeric ``lat`` in ``[-90, 90]`` and
    numeric ``lng`` in ``[-180, 180]``. On any violation a structured error is
    written to ``state['error']``, ``state['no_route']`` is set so downstream
    nodes no-op, and no route can be produced.

    Args:
        state: Evacuation state carrying ``origin`` (``{"lat": ..., "lng": ...}``).

    Returns:
        The same ``state`` — unchanged on success, or carrying ``error`` and
        ``no_route`` on an invalid/missing origin.
    """
    origin = state.get("origin")

    if not isinstance(origin, dict):
        return _reject(state, "missing origin: expected {'lat': ..., 'lng': ...}")

    lat = _coord(origin.get("lat"))
    lng = _coord(origin.get("lng"))

    if lat is None or lng is None:
        return _reject(
            state,
            "invalid origin: latitude and longitude must both be numeric",
        )

    if not (_LAT_MIN <= lat <= _LAT_MAX):
        return _reject(
            state,
            f"invalid origin: latitude {lat} is outside [-90, 90]",
        )

    if not (_LNG_MIN <= lng <= _LNG_MAX):
        return _reject(
            state,
            f"invalid origin: longitude {lng} is outside [-180, 180]",
        )

    return state


def _reject(state: EvacuationState, message: str) -> EvacuationState:
    """Record a structured origin error and mark the request as no-route."""
    errors = list(state.get("errors") or [])
    errors.append(message)
    state["errors"] = errors
    state["error"] = message
    state["no_route"] = True
    return state


__all__ = ["validate_origin"]
