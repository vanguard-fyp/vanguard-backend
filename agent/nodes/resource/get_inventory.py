"""Resource node 2: ``get_inventory`` (code; single DB read).

Reads the ``warehouse_inventory`` row for the requested resource type via
``resources.get_inventory`` and stores ``stock_level``, ``min_threshold``, and
the generated ``status`` (Critical / Low Stock / Sufficient) in
``state['inventory']`` (Req 4.2).

If no inventory record can be retrieved (tool returns ``None``), the pipeline is
marked to abort and an error naming the missing resource type is recorded, so
downstream nodes produce no recommendation (Req 4.9).

The only side effect is the read-only DB access delegated to the tool; the node
itself contains no LLM reasoning.
"""

from __future__ import annotations

from agent.state.resource_state import ResourceState
from agent.tools import resources


def get_inventory(state: ResourceState) -> ResourceState:
    """Retrieve current inventory for the requested resource type (Req 4.2, 4.9).

    Args:
        state: Resource state carrying ``resource_type_id`` (set by
            ``parse_request``).

    Returns:
        The same ``state`` with ``inventory`` set to the inventory row, or with
        ``inventory=None``, an error, and ``abort=True`` when the record is
        missing.
    """
    # Short-circuit if an earlier node already aborted the pipeline.
    if state.get("abort"):
        return state

    resource_type_id = state.get("resource_type_id")
    warehouse_id = state.get("warehouse_id")
    # The stock that matters is the stock at the request's warehouse; without a
    # warehouse the old (type-only) lookup is kept for backward compatibility.
    if not resource_type_id:
        row = None
    elif warehouse_id:
        row = resources.get_inventory(resource_type_id, warehouse_id=warehouse_id)
    else:
        row = resources.get_inventory(resource_type_id)

    if row is None:
        state["inventory"] = None
        state["abort"] = True
        errors = list(state.get("errors") or [])
        errors.append(
            "get_inventory: no warehouse_inventory record for resource type "
            f"{resource_type_id!r}"
            + (f" at warehouse {warehouse_id!r}" if warehouse_id else "")
            + "; aborting without recommendation"
        )
        state["errors"] = errors
        return state

    state["inventory"] = {
        "stock_level": row.get("stock_level"),
        "min_threshold": row.get("min_threshold"),
        "status": row.get("status"),
    }
    return state


__all__ = ["get_inventory"]
