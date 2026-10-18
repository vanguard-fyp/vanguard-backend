"""Evacuation-routing agent state (Req 10)."""

from typing import Any

from agent.state.common_state import CommonState


class EvacuationState(CommonState, total=False):
    """State for the evacuation-route planning agent."""

    origin: dict[str, Any]
    area: str | None  # optional preferred-area / map-input filter (Req 6.7)
    query: str | None  # optional free-text user query
    incident_id: str | None  # optional backing incident id (persisted on route)
    candidates: list[dict[str, Any]]
    route: dict[str, Any] | None
    distance_km: float | None
    eta_minutes: int | None
    safety_level: str | None
    error: str | None  # structured error (e.g. invalid origin, Req 6.2)
    no_route: bool  # short-circuit flag: no route can/should be produced
    persistence_failed: bool  # set by persist when the DB write fails (Req 6.5)
    need: str  # 'shelter' | 'medical' | 'medicine' — what the citizen is looking for
    skip_persist: bool  # personal (citizen) requests are not written to the shared table
    options: list[dict[str, Any]]  # ranked top destinations with reasons (rank_options)
    recommendation: str | None  # one-sentence explanation of the top option
    hazard_zones_checked: bool  # False when the hazard zones could not be read
    prerouted: dict[str, Any]  # poi_id -> RouteData already fetched by rank_options
