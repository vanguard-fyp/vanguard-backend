"""AI Evacuation Route Agent entry point (Req 6.6, 12.2).

``run_evacuation_route`` is the public, synchronous entry function for the
evacuation-route planner. It builds a fresh
:class:`~agent.state.evacuation_state.EvacuationState` from the caller's origin
(and optional area / query / incident context), invokes the compiled evacuation
graph (checkpointed), and maps the final graph state onto a validated
:class:`~agent.models.schemas.EvacuationRouteResult`.

Error paths (Req 6.2, 6.8)
==========================
When ``validate_origin`` rejects the origin (invalid/missing lat/lng) or
``route`` finds no reachable Operational candidate, the final state carries a
structured ``error`` and no route fields. In that case the returned result has
``error`` set and the route-specific fields (``destination_poi_id``,
``destination_name``, ``distance_km``, ``eta_minutes``, ``safety_level``) left
unset, and ``points`` empty — no evacuation route is reported.
"""

from __future__ import annotations

import uuid
from typing import Any

from agent.graphs.evacuation_graph import build_evacuation_graph
from agent.models.schemas import EvacuationRouteResult
from agent.state.evacuation_state import EvacuationState


def _as_float(value: Any) -> float | None:
    """Coerce a value to float, rejecting bools and non-numeric values."""
    if value is None or isinstance(value, bool):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _as_int(value: Any) -> int | None:
    """Coerce a value to int, rejecting bools and non-numeric values."""
    if value is None or isinstance(value, bool):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _as_uuid(value: Any) -> uuid.UUID | None:
    """Coerce a value to a UUID, returning ``None`` when it is not a valid id."""
    if value is None or isinstance(value, uuid.UUID):
        return value
    try:
        return uuid.UUID(str(value))
    except (TypeError, ValueError):
        return None


def _safety_level(value: Any) -> str | None:
    """Return ``value`` if it is a valid safety level, else ``None``."""
    if value in ("Safe", "Caution", "Avoid"):
        return value
    return None


def _points(route_data: Any) -> list[list[float]]:
    """Extract the route polyline points as a list of ``[x, y]`` float pairs."""
    if not isinstance(route_data, dict):
        return []
    raw = route_data.get("points") or []
    points: list[list[float]] = []
    for pair in raw:
        if isinstance(pair, (list, tuple)) and len(pair) >= 2:
            x = _as_float(pair[0])
            y = _as_float(pair[1])
            if x is not None and y is not None:
                points.append([x, y])
    return points


def run_evacuation_route(
    origin: dict,
    *,
    area: str | None = None,
    query: str | None = None,
    incident_id: str | None = None,
    thread_id: str | None = None,
) -> EvacuationRouteResult:
    """Plan an evacuation route for ``origin`` and return a validated result.

    Args:
        origin: The evacuation origin as ``{"lat": ..., "lng": ...}``. An
            invalid or missing origin produces a result with ``error`` set and
            no route fields (Req 6.2).
        area: Optional preferred-area / map-input filter applied to candidate
            selection (Req 6.7).
        query: Optional free-text user query; carried onto the persisted route's
            ``recommendation`` text.
        incident_id: Optional id of the backing incident; stored on the route
            row when a route is persisted.
        thread_id: Optional checkpoint thread id. A random id is generated when
            not supplied (the evacuation flow is stateless across runs, but the
            checkpointer requires a thread id).

    Returns:
        A validated :class:`EvacuationRouteResult`. On the happy path it carries
        the destination identity, ``distance_km``, ``eta_minutes``,
        ``safety_level`` and ``points``. On an invalid origin or when no
        destination is reachable it carries only ``error`` (Req 6.2, 6.8).
    """
    resolved_thread_id = thread_id or str(uuid.uuid4())

    initial: EvacuationState = {
        "thread_id": resolved_thread_id,
        "origin": dict(origin or {}),
        "area": area,
        "query": query,
        "incident_id": incident_id,
        "candidates": [],
    }

    graph = build_evacuation_graph()
    final: dict[str, Any] = graph.invoke(
        initial, config={"configurable": {"thread_id": resolved_thread_id}}
    )

    error = final.get("error")

    # Error path (invalid origin Req 6.2 / no reachable destination Req 6.8):
    # report the structured reason and no route fields.
    if error or final.get("no_route"):
        return EvacuationRouteResult(
            destination_poi_id=None,
            destination_name=None,
            distance_km=None,
            eta_minutes=None,
            safety_level=None,
            points=[],
            error=str(error) if error else "no reachable evacuation destination",
        )

    route_data = final.get("route") or {}

    return EvacuationRouteResult(
        destination_poi_id=_as_uuid(route_data.get("destination_poi_id")),
        destination_name=route_data.get("destination_name"),
        distance_km=_as_float(final.get("distance_km")),
        eta_minutes=_as_int(final.get("eta_minutes")),
        safety_level=_safety_level(final.get("safety_level")),
        points=_points(route_data),
        error=None,
    )


__all__ = ["run_evacuation_route"]
