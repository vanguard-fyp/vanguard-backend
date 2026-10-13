"""Rescue node 2: ``filter_capability`` (deterministic, no LLM).

Narrows ``state['candidates']`` to teams whose capability matches what the
incident requires. The incident may carry an optional capability hint under one
of a few keys (``required_specialization``, ``required_equipment``, or a generic
``required_capability``). When no such hint is present, every candidate is kept
(the capability filter is a no-op) so later nodes still see the full set.

Matching is deterministic and case-insensitive:

- ``specialization`` match: the required specialization equals the team's
  ``specialization`` (case-insensitive).
- ``equipment`` match: the required equipment token appears in the team's
  ``equipment`` list (case-insensitive membership).

A ``capability_match`` boolean is annotated on every kept candidate so that the
``rank`` node can use it as a ranking signal. Teams that fail the required
capability are excluded and recorded in ``state['excluded']`` with a reason
(Req 3.1 ordered pipeline step 2).

Pure code: no network, no LLM. Identical inputs yield identical output.
"""

from __future__ import annotations

from typing import Any

from agent.state.rescue_state import RescueState


def _norm(value: Any) -> str:
    """Lower-cased, stripped string form of ``value`` (``""`` when unusable)."""
    if value is None:
        return ""
    return str(value).strip().lower()


def _required_hints(incident: dict[str, Any]) -> tuple[str, list[str]]:
    """Extract the required specialization and required equipment tokens.

    Returns a ``(required_specialization, required_equipment)`` pair. Empty
    values signal "no requirement of this kind".
    """
    spec = _norm(
        incident.get("required_specialization")
        or incident.get("required_capability")
    )

    equip_raw = incident.get("required_equipment")
    equipment: list[str] = []
    if isinstance(equip_raw, (list, tuple, set)):
        equipment = [_norm(item) for item in equip_raw if _norm(item)]
    elif _norm(equip_raw):
        equipment = [_norm(equip_raw)]

    return spec, equipment


def _team_matches(
    team: dict[str, Any], required_spec: str, required_equipment: list[str]
) -> bool:
    """Deterministically decide whether a team meets the required capability."""
    if required_spec:
        if _norm(team.get("specialization")) != required_spec:
            return False

    if required_equipment:
        raw = team.get("equipment")
        have = {
            _norm(item)
            for item in (raw if isinstance(raw, (list, tuple, set)) else [raw])
            if _norm(item)
        }
        # Every required equipment token must be present on the team.
        if not all(token in have for token in required_equipment):
            return False

    return True


def filter_capability(state: RescueState) -> RescueState:
    """Filter candidates by capability/specialization match vs the incident.

    If the incident declares no capability requirement, all candidates are kept
    and annotated ``capability_match=True``. Otherwise, non-matching teams are
    removed from ``state['candidates']`` and appended to ``state['excluded']``
    with a reason.

    Args:
        state: Rescue state carrying ``candidates`` and ``incident``.

    Returns:
        The same ``state`` with ``candidates`` filtered and each surviving
        candidate annotated with a ``capability_match`` boolean.
    """
    incident = state.get("incident") or {}
    candidates = list(state.get("candidates") or [])
    excluded = list(state.get("excluded") or [])

    required_spec, required_equipment = _required_hints(incident)
    has_requirement = bool(required_spec or required_equipment)

    kept: list[dict[str, Any]] = []
    for team in candidates:
        matches = _team_matches(team, required_spec, required_equipment)
        if has_requirement and not matches:
            excluded.append(
                {
                    "team_id": team.get("id"),
                    "reason": "capability mismatch",
                }
            )
            continue
        annotated = dict(team)
        # Without a requirement every team trivially "matches".
        annotated["capability_match"] = True if not has_requirement else matches
        kept.append(annotated)

    state["candidates"] = kept
    state["excluded"] = excluded
    return state


__all__ = ["filter_capability"]
