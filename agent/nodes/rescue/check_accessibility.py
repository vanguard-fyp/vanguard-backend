"""Rescue node 4: ``check_accessibility`` (deterministic, no LLM).

For each remaining candidate, checks road accessibility to the incident via
``gis.check_accessibility(team, incident)``. Per Req 3.8, a team whose road
accessibility is not accessible — or cannot be determined (undeterminable is
treated as not accessible) — is excluded from ranking and the exclusion reason
is recorded in ``state['excluded']``.

Surviving candidates are annotated with ``accessible=True`` and, when the
accessibility check returned a road distance, an ``accessibility_distance_km``
value (kept separate from the Haversine ``distance_km`` used for ranking).

The ``gis.check_accessibility`` tool catches its own external-service failures
and reports them as ``accessible=False`` with a reason, so this node never sees
raw exceptions. No LLM is used.
"""

from __future__ import annotations

from typing import Any

from agent.state.rescue_state import RescueState
from agent.tools.gis import check_accessibility as gis_check_accessibility


def check_accessibility(state: RescueState) -> RescueState:
    """Exclude candidates that are not road-accessible to the incident.

    Args:
        state: Rescue state carrying ``candidates`` and ``incident``.

    Returns:
        The same ``state`` with inaccessible/undeterminable teams removed from
        ``candidates`` and appended to ``excluded`` with a reason. Surviving
        teams are annotated ``accessible=True``.
    """
    incident = state.get("incident") or {}
    candidates = list(state.get("candidates") or [])
    excluded = list(state.get("excluded") or [])

    kept: list[dict[str, Any]] = []
    for team in candidates:
        result = gis_check_accessibility(team, incident)
        if not result.accessible:
            excluded.append(
                {
                    "team_id": team.get("id"),
                    "reason": f"not accessible ({result.reason or 'undeterminable'})",
                }
            )
            continue

        annotated = dict(team)
        annotated["accessible"] = True
        if result.distance_km is not None:
            annotated["accessibility_distance_km"] = result.distance_km
        kept.append(annotated)

    state["candidates"] = kept
    state["excluded"] = excluded
    return state


__all__ = ["check_accessibility"]
