"""Rescue node 6: ``rank`` (deterministic strict total order, no LLM).

Produces a deterministic strict total ordering of the surviving candidate teams
(Req 3.4, 3.5). The ordering is pure code — no LLM — so identical inputs always
yield an identical ranking.

================================================================================
Composite score (higher is better; teams are ordered best-first)
================================================================================

Each candidate is reduced to a composite score built from five documented
signals, every one normalised into ``[0.0, 1.0]`` and combined with fixed
weights. The signals correspond exactly to the five factors named in Req 3.4
(capability match, computed distance, road accessibility, team capacity, and
incident priority):

    composite = ( W_CAPABILITY    * capability_component     # Req 3.4 capability
                + W_DISTANCE      * distance_component       # Req 3.4 distance
                + W_ACCESSIBILITY * accessibility_component   # Req 3.4 accessibility
                + W_CAPACITY      * capacity_component        # Req 3.4 capacity
                + W_PRIORITY      * priority_component )       # Req 3.4 incident priority

with weights (they sum to 1.0, chosen so capability dominates, then distance,
then accessibility, then capacity, then incident priority):

    W_CAPABILITY    = 0.35
    W_DISTANCE      = 0.25
    W_ACCESSIBILITY = 0.20
    W_CAPACITY      = 0.12
    W_PRIORITY      = 0.08

Component definitions (each in ``[0.0, 1.0]``, higher = more preferred):

- capability_component: ``1.0`` when ``capability_match`` is truthy, else
  ``0.0``.
- distance_component: closeness, ``1.0 / (1.0 + distance_km)`` where
  ``distance_km >= 0``. A distance of 0 km scores 1.0 and the score decays
  monotonically toward 0 as distance grows, so a smaller distance always scores
  higher.
- accessibility_component: ``1.0`` when ``accessible`` is truthy, else ``0.0``
  (inaccessible teams are normally already excluded upstream, but this keeps the
  signal well-defined).
- capacity_component: ``1.0`` when ``capacity_met`` is truthy, else a partial
  credit of ``available_capacity / required_capacity`` clamped to ``[0, 1]``;
  when the required capacity is unknown, any positive capacity scores ``1.0``.
- priority_component: the incident priority mapped into ``[0, 1]`` by dividing a
  numeric priority score (0–100) by 100, or mapping the categorical priority
  ``Critical/High/Medium/Low`` to ``1.0/0.75/0.5/0.25``. This is identical for
  every candidate of the same incident, so it never affects the *relative*
  order of two teams for one incident — it is included to satisfy Req 3.4 and to
  make cross-incident composite scores comparable.

================================================================================
Strict total order and tie-breaks (Req 3.5)
================================================================================

Teams are sorted by a tuple key so the order is a strict total order with fully
deterministic tie-breaks. In priority order:

1. Higher composite score first.
2. Tie-break 1 — smaller ``distance_km`` first.
3. Tie-break 2 — greater ``available_capacity`` first.
4. Tie-break 3 — lower ``rescue_teams`` identifier first (string comparison of
   the id). Ids are unique, so this final key guarantees a *strict* total order:
   no two distinct teams can compare equal.

Because every tie is ultimately broken by the unique team id, identical inputs
always produce an identical, reproducible ordering.
"""

from __future__ import annotations

from typing import Any

from agent.state.rescue_state import RescueState

# --- Composite weights (sum to 1.0) -----------------------------------------
W_CAPABILITY = 0.35
W_DISTANCE = 0.25
W_ACCESSIBILITY = 0.20
W_CAPACITY = 0.12
W_PRIORITY = 0.08

# Categorical incident-priority mapping into [0, 1].
_PRIORITY_LEVELS = {
    "critical": 1.0,
    "high": 0.75,
    "medium": 0.5,
    "low": 0.25,
}


def _distance_component(distance_km: float) -> float:
    """Closeness in ``[0, 1]``; 1.0 at 0 km, decaying monotonically."""
    d = distance_km if distance_km >= 0 else 0.0
    return 1.0 / (1.0 + d)


def _priority_component(incident: dict[str, Any]) -> float:
    """Incident priority normalised into ``[0, 1]`` (same for all candidates)."""
    score = incident.get("priority_score", incident.get("ai_priority_score"))
    if isinstance(score, (int, float)) and not isinstance(score, bool):
        return max(0.0, min(1.0, float(score) / 100.0))

    label = incident.get("priority", incident.get("severity"))
    if isinstance(label, str):
        return _PRIORITY_LEVELS.get(label.strip().lower(), 0.5)

    return 0.5


def _capacity_component(team: dict[str, Any]) -> float:
    """Capacity preference in ``[0, 1]`` using capacity annotations."""
    if team.get("capacity_met"):
        return 1.0
    capacity = team.get("available_capacity")
    shortfall = team.get("capacity_shortfall")
    if (
        isinstance(capacity, int)
        and isinstance(shortfall, int)
        and (capacity + shortfall) > 0
    ):
        required = capacity + shortfall
        return max(0.0, min(1.0, capacity / required))
    # Unknown requirement: any positive capacity is full credit.
    return 1.0 if isinstance(capacity, int) and capacity > 0 else 0.0


def _composite_score(team: dict[str, Any], incident: dict[str, Any]) -> float:
    """Compute the weighted composite score (higher is better)."""
    capability_component = 1.0 if team.get("capability_match") else 0.0
    distance_component = _distance_component(float(team.get("distance_km", 0.0) or 0.0))
    accessibility_component = 1.0 if team.get("accessible", True) else 0.0
    capacity_component = _capacity_component(team)
    priority_component = _priority_component(incident)

    return (
        W_CAPABILITY * capability_component
        + W_DISTANCE * distance_component
        + W_ACCESSIBILITY * accessibility_component
        + W_CAPACITY * capacity_component
        + W_PRIORITY * priority_component
    )


def _sort_key(team: dict[str, Any]) -> tuple[float, float, int, str]:
    """Build the strict-total-order sort key for a scored candidate.

    Python sorts ascending, so each component is negated/oriented to express
    "best first":

    - ``-composite_score``: higher score sorts earlier.
    - ``distance_km``: smaller distance sorts earlier (tie-break 1).
    - ``-available_capacity``: greater capacity sorts earlier (tie-break 2).
    - ``team_id``: lower id string sorts earlier (tie-break 3, unique → strict).
    """
    composite = float(team.get("composite_score", 0.0))
    distance = float(team.get("distance_km", 0.0) or 0.0)
    capacity = team.get("available_capacity", 0)
    capacity_int = capacity if isinstance(capacity, int) else 0
    team_id = str(team.get("id", ""))
    return (-composite, distance, -capacity_int, team_id)


def rank(state: RescueState) -> RescueState:
    """Rank candidates into a deterministic strict total order (best first).

    Each candidate is annotated with its ``composite_score`` and the sorted
    result is stored in ``state['ranked']``.

    Args:
        state: Rescue state carrying ``candidates`` and ``incident``.

    Returns:
        The same ``state`` with ``ranked`` set to the ordered candidate list.
    """
    incident = state.get("incident") or {}
    candidates = list(state.get("candidates") or [])

    scored: list[dict[str, Any]] = []
    for team in candidates:
        annotated = dict(team)
        annotated["composite_score"] = _composite_score(team, incident)
        scored.append(annotated)

    scored.sort(key=_sort_key)
    state["ranked"] = scored
    return state


__all__ = ["rank"]
