"""Rescue node 7: ``recommend_team`` (deterministic, no LLM).

Selects the single best rescue team from the ranked candidate list produced by
:func:`agent.nodes.rescue.rank.rank`. Because ``rank`` emits a strict total
order (best-first), the recommended team is simply the first element.

When no candidate survived the earlier filtering/ranking stages, a structured
"no suitable team" marker is recorded on the state (Req 3.12) so the agent can
return an explanatory result instead of a recommendation. This node performs no
network I/O and no LLM calls — it is pure selection code.

State effects
=============
On success:

- ``state['recommended_team']`` — the chosen ranked candidate dict (carries the
  ``composite_score`` and ``distance_km`` annotations added upstream).
- ``state['recommended_team_id']`` — the chosen team's id.

On an empty ranking (Req 3.12):

- ``state['recommended_team']`` — ``None``.
- ``state['recommended_team_id']`` — ``None``.
- ``state['no_suitable_team']`` — ``True`` (the structured marker).
- an ``errors`` entry describing the condition.
"""

from __future__ import annotations

from typing import Any

from agent.state.rescue_state import RescueState

_NO_TEAM_MESSAGE = "no suitable rescue team available after filtering and ranking"


def recommend_team(state: RescueState) -> RescueState:
    """Pick the top-ranked team, or flag that none is suitable (Req 3.11, 3.12).

    Args:
        state: Rescue state carrying ``ranked`` (best-first). If a prior node
            recorded a ``coordinate_error`` the ranking will be empty.

    Returns:
        The same ``state`` with ``recommended_team`` / ``recommended_team_id``
        set to the best candidate, or with the ``no_suitable_team`` marker set
        when ``ranked`` is empty.
    """
    ranked: list[dict[str, Any]] = list(state.get("ranked") or [])

    if not ranked:
        state["recommended_team"] = None
        state["recommended_team_id"] = None
        # Only flag the generic "no suitable team" marker when the empty ranking
        # is NOT caused by an upstream coordinate error, which carries its own
        # structured error (Req 3.7).
        if not state.get("coordinate_error"):
            state["no_suitable_team"] = True
            errors = list(state.get("errors") or [])
            errors.append(_NO_TEAM_MESSAGE)
            state["errors"] = errors
        return state

    top = ranked[0]
    state["recommended_team"] = top
    state["recommended_team_id"] = (
        str(top.get("id")) if top.get("id") is not None else None
    )
    state["no_suitable_team"] = False
    return state


__all__ = ["recommend_team"]
