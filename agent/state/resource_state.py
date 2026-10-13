"""Resource-allocation agent state (Req 10)."""

from agent.state.common_state import CommonState


class ResourceState(CommonState, total=False):
    """State for the resource-allocation agent."""

    request: dict
    resource_type_id: str | None
    quantity_requested: int | None
    urgency: str | None
    incident_id: str | None
    inventory: dict | None
    committed_qty: int
    available_qty: int
    recommended_qty: int | None
    shortage_qty: int | None
    availability_status: str | None
    incident_priority: int | None
    recommendation_rationale: str | None
    recommendation: dict | None
    abort: bool
    warehouse_id: str | None
    request_id: str | None
    competing_pending_qty: int | None
