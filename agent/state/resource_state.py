"""Resource-allocation agent state (Req 10)."""

from typing import Any

from agent.state.common_state import CommonState


class ResourceState(CommonState, total=False):
    """State for the resource-allocation agent."""

    request: dict[str, Any]
    resource_type_id: str | None
    quantity_requested: int | None
    urgency: str | None
    incident_id: str | None
    inventory: dict[str, Any] | None
    committed_qty: int
    available_qty: int
    recommended_qty: int | None
    shortage_qty: int | None
    availability_status: str | None
    incident_priority: int | None
    recommendation_rationale: str | None
    recommendation: dict[str, Any] | None
    abort: bool
    warehouse_id: str | None
    request_id: str | None
    competing_pending_qty: int | None
