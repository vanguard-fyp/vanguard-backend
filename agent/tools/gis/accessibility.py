"""Road accessibility between a team and an incident (uses OSRM routing)."""

from __future__ import annotations

from typing import Any

from agent.tools.gis.routing import get_route
from agent.tools.gis.types import AccessibilityResult


def _extract_coords(entity: dict[str, Any]) -> tuple[float, float] | None:
    """Pull a (lat, lng) pair from a team/incident dict, or None if unusable."""
    lat = entity.get("lat")
    lng = entity.get("lng")
    if lat is None or lng is None:
        return None
    try:
        return float(lat), float(lng)
    except (TypeError, ValueError):
        return None


def check_accessibility(
    team: dict[str, Any], incident: dict[str, Any]
) -> AccessibilityResult:
    """Whether an incident is reachable by road from a team.

    Uses get_route between the two coordinates. Missing coordinates or an
    undeterminable route yield accessible=False with a reason.
    """
    team_coords = _extract_coords(team)
    incident_coords = _extract_coords(incident)

    if team_coords is None or incident_coords is None:
        return AccessibilityResult(accessible=False, distance_km=None, reason="missing coordinates")

    route = get_route(team_coords, incident_coords)
    if route is None:
        return AccessibilityResult(accessible=False, distance_km=None, reason="undeterminable")

    return AccessibilityResult(accessible=True, distance_km=route.distance_km, reason=None)


__all__ = ["check_accessibility"]
