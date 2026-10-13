"""Resource node 5: ``compute_availability`` (deterministic, no LLM).

Computes the available quantity for the requested resource type in application
code (Req 4.3):

    available_qty = max(0, stock_level - committed_qty)

and records the generated inventory status (Critical / Low Stock / Sufficient)
in ``state['availability_status']``. The LLM performs none of this arithmetic.

Guards against a missing (``None``) inventory left by ``get_inventory``: when
the pipeline has aborted or inventory is absent, no availability is computed
and ``available_qty`` is left at 0 (Req 4.9).

Pure code: identical inputs always yield identical outputs (Req 11.2).
"""

from __future__ import annotations

from agent.state.resource_state import ResourceState


def _as_non_negative_int(value: object) -> int:
    """Coerce ``value`` to a non-negative int, treating junk as 0."""
    if isinstance(value, bool):
        return 0
    if isinstance(value, int):
        return value if value > 0 else 0
    if isinstance(value, float):
        return int(value) if value > 0 and value == int(value) else 0
    if isinstance(value, str):
        try:
            parsed = int(value.strip())
        except (ValueError, TypeError):
            return 0
        return parsed if parsed > 0 else 0
    return 0


def compute_availability(state: ResourceState) -> ResourceState:
    """Compute available quantity and availability status (Req 4.3).

    Args:
        state: Resource state carrying ``inventory`` (with ``stock_level`` and
            generated ``status``) and ``committed_qty``.

    Returns:
        The same ``state`` with ``available_qty`` and ``availability_status``
        set. On an aborted pipeline or missing inventory, ``available_qty`` is
        set to 0 and ``availability_status`` to ``None``.
    """
    inventory = state.get("inventory")
    if state.get("abort") or not inventory:
        state["available_qty"] = 0
        state["availability_status"] = None
        return state

    stock_level = _as_non_negative_int(inventory.get("stock_level"))
    committed_qty = _as_non_negative_int(state.get("committed_qty"))

    state["available_qty"] = max(0, stock_level - committed_qty)
    state["availability_status"] = inventory.get("status")
    return state


__all__ = ["compute_availability"]
