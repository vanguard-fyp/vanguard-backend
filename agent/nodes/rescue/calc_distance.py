"""Rescue node 3: ``calc_distance`` (deterministic, no LLM).

Computes the great-circle distance (Haversine km, via
``gis.calculate_distance``) between each candidate team and the incident, in
code — never via the LLM (Req 3.3).

Coordinate validity rules (Req 3.7):

- If a **candidate team's** coordinates are null or outside valid latitude
  (-90..90) / longitude (-180..180) ranges, that team is excluded from ranking
  and recorded in ``state['excluded']`` with a reason. Processing of the other
  teams continues.
- If the **incident's** coordinates are null or invalid, a structured error is
  recorded (``state['errors']`` plus the sentinel ``state['coordinate_error']``)
  and the candidate list is cleared so that no downstream node can produce a
  draft mission. The error carries enough context for the caller to return a
  structured error result.

On success each surviving candidate is annotated with ``distance_km``.

Pure code: no network, no LLM. Identical inputs yield identical output.
"""

from __future__ import annotations

from typing import Any

from agent.state.rescue_state import RescueState
from agent.tools.gis import calculate_distance

_LAT_MIN, _LAT_MAX = -90.0, 90.0
_LNG_MIN, _LNG_MAX = -180.0, 180.0


def _valid_coords(entity: dict[str, Any]) -> tuple[float, float] | None:
    """Return a validated ``(lat, lng)`` pair, or ``None`` if null/out of range.

    ``None``/missing values, non-numeric values, booleans, and values outside
    the valid latitude/longitude ranges all yield ``None``.
    """
    lat = entity.get("lat")
    lng = entity.get("lng")
    if lat is None or lng is None:
        return None
    if isinstance(lat, bool) or isinstance(lng, bool):
        return None
    try:
        lat_f = float(lat)
        lng_f = float(lng)
    except (TypeError, ValueError):
        return None
    if not (_LAT_MIN <= lat_f <= _LAT_MAX):
        return None
    if not (_LNG_MIN <= lng_f <= _LNG_MAX):
        return None
    return lat_f, lng_f


def calc_distance(state: RescueState) -> RescueState:
    """Annotate each candidate with ``distance_km`` to the incident.

    Teams with invalid coordinates are excluded with a reason. If the incident
    coordinates are invalid, a structured error is set and no candidates
    survive, so no mission can be produced downstream (Req 3.7).

    Args:
        state: Rescue state carrying ``candidates`` and ``incident``.

    Returns:
        The same ``state`` with validated candidates annotated with
        ``distance_km`` — or an error flag set when the incident coordinates
        are invalid.
    """
    incident = state.get("incident") or {}
    candidates = list(state.get("candidates") or [])
    excluded = list(state.get("excluded") or [])
    errors = list(state.get("errors") or [])

    incident_coords = _valid_coords(incident)
    if incident_coords is None:
        # Incident coordinates invalid → structured error, no mission (Req 3.7).
        message = "invalid incident coordinates: cannot compute distances"
        errors.append(message)
        state["errors"] = errors
        state["coordinate_error"] = message
        state["candidates"] = []
        state["excluded"] = excluded
        return state

    inc_lat, inc_lng = incident_coords

    kept: list[dict[str, Any]] = []
    for team in candidates:
        team_coords = _valid_coords(team)
        if team_coords is None:
            excluded.append(
                {
                    "team_id": team.get("id"),
                    "reason": "invalid or missing team coordinates",
                }
            )
            continue

        team_lat, team_lng = team_coords
        distance = calculate_distance(team_lat, team_lng, inc_lat, inc_lng)
        annotated = dict(team)
        annotated["distance_km"] = distance
        kept.append(annotated)

    state["candidates"] = kept
    state["excluded"] = excluded
    state["errors"] = errors
    return state


__all__ = ["calc_distance"]
