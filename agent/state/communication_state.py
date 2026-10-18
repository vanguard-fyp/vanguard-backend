"""Communication / alert-drafting agent state (Req 10)."""

from typing import Any

from agent.state.common_state import CommonState


class CommunicationState(CommonState, total=False):
    """State for the public-communication / alert-drafting agent."""

    incident: dict[str, Any]
    severity: str | None
    district: str | None
    state: str | None  # affected state (for State/District targeting)
    disaster_type: str | None
    shelters: list[dict[str, Any]]
    draft: dict[str, Any] | None
    missing_fields: list[str]

    # Publish-step inputs / outputs (HIL-gated side effect; Req 5.4, 5.5).
    issued_by_user_id: str | None
    target_state: str | None
    target_districts: list[str]
    lat: float | None
    lng: float | None
    radius_km: float | None
    published: bool
    announcement_id: str | None
    error: str | None
