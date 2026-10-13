"""Resource node 3: ``get_allocations`` (code; DB read + deterministic sum).

Reads existing ``resource_requests`` for the same resource type that represent
quantities already committed to prior allocations, and sums their
``quantity_requested`` into ``state['committed_qty']`` (Req 4.1c).

Committed statuses are those that remove stock from the available pool: an
approved request, and any request already dispatched. The sum is computed in
application code (no LLM).
"""

from __future__ import annotations

from agent.state.resource_state import ResourceState
from agent.tools import resources

# IMPORTANT: approving a request already DEDUCTS its quantity from
# warehouse_inventory.stock_level (resource_service.approve_resource_request),
# so Approved/Dispatched quantities are already out of the stock figure and
# must NOT be subtracted again (doing so double-counted every approval).
# Nothing is "reserved" between approval and deduction in this schema, so the
# committed quantity to subtract is zero; pending demand from OTHER requests is
# reported separately as competing demand (not subtracted).
COMMITTED_STATUSES: tuple[str, ...] = ()
PENDING_STATUS = "Pending Approval"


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


def get_allocations(state: ResourceState) -> ResourceState:
    """Sum quantities committed to prior allocations for the resource type.

    Args:
        state: Resource state carrying ``resource_type_id``.

    Returns:
        The same ``state`` with ``committed_qty`` set to the summed committed
        quantity (0 when there are none).
    """
    if state.get("abort"):
        state.setdefault("committed_qty", 0)
        return state

    resource_type_id = state.get("resource_type_id")
    warehouse_id = state.get("warehouse_id")
    request_id = state.get("request_id")
    committed = 0
    competing = 0
    if resource_type_id:
        for status in COMMITTED_STATUSES:
            for row in resources.get_requests(resource_type_id, status=status):
                committed += _as_non_negative_int(row.get("quantity_requested"))
        for row in resources.get_requests(resource_type_id, status=PENDING_STATUS):
            if request_id and str(row.get("id")) == str(request_id):
                continue
            if warehouse_id and str(row.get("warehouse_id")) != str(warehouse_id):
                continue
            competing += _as_non_negative_int(row.get("quantity_requested"))
    state["competing_pending_qty"] = competing

    state["committed_qty"] = committed
    return state


__all__ = ["get_allocations", "COMMITTED_STATUSES"]
