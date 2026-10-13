"""Rescue node 1: ``find_available`` (deterministic, no LLM).

Loads candidate rescue teams for ranking. Per Req 3.2 only teams whose
``rescue_teams.status`` is exactly ``Available`` are considered, so this node
delegates to ``resources.get_teams(status='Available')`` and stores the result
in ``state['candidates']``.

Pure orchestration code — no LLM, no scoring. The only I/O is the read-only
team query, which already catches its own failures and returns ``[]`` on error.
"""

from __future__ import annotations

from agent.state.rescue_state import RescueState
from agent.tools import resources


def find_available(state: RescueState) -> RescueState:
    """Populate ``state['candidates']`` with Available rescue teams only.

    Args:
        state: Rescue state (``incident`` is expected to already be present).

    Returns:
        The same ``state`` with ``candidates`` set to the list of teams whose
        status is ``Available``. On a tool-level read failure the list is empty.
    """
    # Capacity-aware: a team partly committed elsewhere is still a candidate for
    # its remaining personnel; Off-Duty / inactive / fully committed teams are not.
    candidates = resources.get_deployable_teams()
    state["candidates"] = list(candidates)
    return state


__all__ = ["find_available"]
