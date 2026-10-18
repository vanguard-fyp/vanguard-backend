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

import threading
import time
import uuid
from typing import Any, Literal

from agent.graphs.evacuation_graph import build_evacuation_graph
from agent.models.schemas import EvacuationOption, EvacuationRouteResult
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


_SafetyLevel = Literal["Safe", "Caution", "Avoid"]
_SAFETY_LEVELS: tuple[_SafetyLevel, ...] = ("Safe", "Caution", "Avoid")


def _safety_level(value: Any) -> _SafetyLevel | None:
    """Return ``value`` if it is a valid safety level, else ``None``."""
    return next((level for level in _SAFETY_LEVELS if level == value), None)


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


# Personal (non-persisted) plans are reused for a few minutes per ~110 m cell
# and need, so repeated taps / several people at the same spot do not redo the
# place lookup, routing and LLM work. Location changes beyond the cell miss.
_PLAN_TTL_S = 300
_plan_cache: dict[tuple[Any, ...], tuple[float, EvacuationRouteResult]] = {}
_plan_lock = threading.Lock()


def _plan_key(origin: dict[str, Any], need: str) -> tuple[Any, ...] | None:
    lat, lng = _as_float((origin or {}).get("lat")), _as_float((origin or {}).get("lng"))
    if lat is None or lng is None:
        return None
    return (round(lat, 3), round(lng, 3), need)


def clear_plan_cache() -> None:
    with _plan_lock:
        _plan_cache.clear()


def run_evacuation_route(
    origin: dict[str, Any],
    *,
    area: str | None = None,
    query: str | None = None,
    incident_id: str | None = None,
    thread_id: str | None = None,
    persist: bool = True,
    need: str = "shelter",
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
        need: What the citizen is looking for: ``shelter`` (default),
            ``medical`` or ``medicine``. Changes which place types rank first.
        persist: Write the recommended route to ``evacuation_routes``. Personal
            citizen requests pass ``False`` so they do not appear on the shared
            map layer.

    Returns:
        A validated :class:`EvacuationRouteResult`. On the happy path it carries
        the destination identity, ``distance_km``, ``eta_minutes``,
        ``safety_level`` and ``points``. On an invalid origin or when no
        destination is reachable it carries only ``error`` (Req 6.2, 6.8).
    """
    cache_key = _plan_key(origin, need) if (not persist and not area and not query and not incident_id) else None
    if cache_key is not None:
        with _plan_lock:
            hit = _plan_cache.get(cache_key)
        if hit and hit[0] > time.monotonic():
            return hit[1].model_copy(deep=True)

    result = _plan(origin, area=area, query=query, incident_id=incident_id,
                   thread_id=thread_id, persist=persist, need=need)
    if cache_key is not None and result.error is None and result.options:
        with _plan_lock:
            _plan_cache[cache_key] = (time.monotonic() + _PLAN_TTL_S, result)
    return result


def _plan(
    origin: dict[str, Any],
    *,
    area: str | None,
    query: str | None,
    incident_id: str | None,
    thread_id: str | None,
    persist: bool,
    need: str,
) -> EvacuationRouteResult:
    resolved_thread_id = thread_id or str(uuid.uuid4())

    initial: EvacuationState = {
        "thread_id": resolved_thread_id,
        "origin": dict(origin or {}),
        "area": area,
        "query": query,
        "incident_id": incident_id,
        "candidates": [],
        "skip_persist": not persist,
        "need": need,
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
    safety = _safety_level(final.get("safety_level"))
    chosen_id = str(route_data.get("destination_poi_id"))

    options: list[EvacuationOption] = []
    for raw in final.get("options") or []:
        try:
            opt = dict(raw)
            opt["destination_poi_id"] = _as_uuid(opt.get("destination_poi_id"))
            # The chosen destination carries the assessed safety level.
            if safety and str(raw.get("destination_ref")) == chosen_id:
                opt["safety_level"] = safety
            options.append(EvacuationOption.model_validate(opt))
        except Exception:  # noqa: BLE001 — a malformed option is just skipped
            continue

    return EvacuationRouteResult(
        destination_poi_id=_as_uuid(route_data.get("destination_poi_id")),
        destination_name=route_data.get("destination_name"),
        distance_km=_as_float(final.get("distance_km")),
        eta_minutes=_as_int(final.get("eta_minutes")),
        safety_level=safety,
        points=_points(route_data),
        error=None,
        options=options,
        recommendation=final.get("recommendation") if options else None,
        need=final.get("need") or need,
        hazard_zones_checked=final.get("hazard_zones_checked"),
        destination_ref=str(route_data.get("destination_poi_id")) if route_data.get("destination_poi_id") else None,
    )


__all__ = ["run_evacuation_route", "clear_plan_cache"]
