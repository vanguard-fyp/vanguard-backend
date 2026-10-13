"""Evacuation-routing agent state (Req 10)."""

from agent.state.common_state import CommonState


class EvacuationState(CommonState, total=False):
    """State for the evacuation-route planning agent."""

    origin: dict
    area: str | None  # optional preferred-area / map-input filter (Req 6.7)
    query: str | None  # optional free-text user query
    incident_id: str | None  # optional backing incident id (persisted on route)
    candidates: list[dict]
    route: dict | None
    distance_km: float | None
    eta_minutes: int | None
    safety_level: str | None
    error: str | None  # structured error (e.g. invalid origin, Req 6.2)
    no_route: bool  # short-circuit flag: no route can/should be produced
    persistence_failed: bool  # set by persist when the DB write fails (Req 6.5)
