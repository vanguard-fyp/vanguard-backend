"""Rescue node 5: ``check_capacity`` (deterministic, no LLM).

Compares each candidate team's available personnel (``personnel_count``)
against the incident's personnel need and annotates the candidate. The incident
may express its need under ``required_personnel`` / ``personnel_needed``; when
absent, a need of ``1`` is assumed (any team with at least one person can be
dispatched).

Annotations added to each candidate:

- ``available_capacity``: the team's non-negative ``personnel_count`` as an int
  (``0`` when missing/invalid). This is the capacity signal used by ``rank``
  and the capacity tie-break (Req 3.5).
- ``capacity_met``: ``True`` when ``available_capacity >= required_personnel``.
- ``capacity_shortfall``: ``max(0, required_personnel - available_capacity)``.

This node annotates only; it does not exclude teams, so that ranking can still
surface the best-available partial-capacity option. Pure code: no LLM.
"""

from __future__ import annotations

from typing import Any

from agent.state.rescue_state import RescueState


def _non_negative_int(value: Any, default: int = 0) -> int:
    """Coerce ``value`` to a non-negative int, else ``default``."""
    if isinstance(value, bool):
        return default
    if isinstance(value, int):
        return value if value >= 0 else default
    if isinstance(value, float):
        return int(value) if value >= 0 and value == int(value) else default
    if isinstance(value, str):
        try:
            parsed = int(value.strip())
        except (ValueError, TypeError):
            return default
        return parsed if parsed >= 0 else default
    return default


def check_capacity(state: RescueState) -> RescueState:
    """Annotate each candidate with capacity vs the incident's personnel need.

    Args:
        state: Rescue state carrying ``candidates`` and ``incident``.

    Returns:
        The same ``state`` with each candidate annotated with
        ``available_capacity``, ``capacity_met``, and ``capacity_shortfall``.
    """
    incident = state.get("incident") or {}
    candidates = list(state.get("candidates") or [])

    required = _non_negative_int(
        incident.get("required_personnel", incident.get("personnel_needed")),
        default=1,
    )

    annotated_list: list[dict[str, Any]] = []
    for team in candidates:
        # Prefer the authoritative available headcount (capacity_service);
        # fall back to the roster size for callers that pass raw team rows.
        if team.get("available_personnel") is not None:
            capacity = _non_negative_int(team.get("available_personnel"), default=0)
        else:
            capacity = _non_negative_int(team.get("personnel_count"), default=0)
        annotated = dict(team)
        annotated["available_capacity"] = capacity
        annotated["capacity_met"] = capacity >= required
        annotated["capacity_shortfall"] = max(0, required - capacity)
        annotated_list.append(annotated)

    state["candidates"] = annotated_list
    return state


__all__ = ["check_capacity"]
