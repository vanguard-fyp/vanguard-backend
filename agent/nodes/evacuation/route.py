"""Evacuation node 3: ``route`` (deterministic, no LLM).

For the best candidate destination(s) this node obtains the driving route
geometry and distance from OSRM via ``gis.get_route`` (Req 6.3). Candidates are
already ordered nearest-first by ``select_candidates``; the node walks them in
order and keeps the first one for which OSRM returns a usable route, so an
unroutable nearest candidate transparently falls through to the next.

The destination name is resolved from the POI record when present; otherwise it
is backfilled from Nominatim via ``gis.geocode`` (Req 6.3). All external calls
go through the resilient ``gis`` tool, which returns ``None``/``[]`` on failure
and never raises into node logic.

The chosen route (and its raw OSRM distance/duration) is stored on
``state['route']`` for ``compute_metrics`` to turn into distance_km / ETA.
No distance or ETA is derived here beyond carrying the raw OSRM values forward.

Short-circuits when the request was marked no-route upstream, or when there are
no candidates. When no candidate is reachable, ``state['no_route']`` is set with
a structured reason (Req 6.8) so no route is produced downstream.

Pure orchestration code: no LLM. The only I/O is the resilient OSRM/Nominatim
tool calls.
"""

from __future__ import annotations

from typing import Any

from agent.state.evacuation_state import EvacuationState
from agent.tools import gis


def _coords(entity: dict[str, Any]) -> tuple[float, float] | None:
    """Pull a usable ``(lat, lng)`` pair from a POI/origin dict, else ``None``."""
    lat = entity.get("lat")
    lng = entity.get("lng")
    if lat is None or lng is None or isinstance(lat, bool) or isinstance(lng, bool):
        return None
    try:
        return float(lat), float(lng)
    except (TypeError, ValueError):
        return None


def _destination_name(poi: dict[str, Any], dest: tuple[float, float]) -> str | None:
    """Resolve a destination name from the POI, falling back to geocoding."""
    name = poi.get("name")
    if isinstance(name, str) and name.strip():
        return name.strip()

    # Backfill the name from Nominatim (Req 6.3); resilient tool, may be None.
    result = gis.geocode(f"{dest[0]}, {dest[1]}")
    if result is not None:
        return result.display_name
    return None


def route(state: EvacuationState) -> EvacuationState:
    """Compute the OSRM route to the best reachable candidate (Req 6.3).

    Walks candidates nearest-first and selects the first with a usable OSRM
    route, storing the route geometry/raw metrics and destination identity on
    ``state['route']``. If none is reachable, marks the request no-route with a
    structured reason (Req 6.8).

    Args:
        state: Evacuation state carrying ``origin`` and ``candidates``.

    Returns:
        The same ``state`` with ``route`` set, or ``no_route``/``error`` set
        when no candidate could be routed to.
    """
    if _blocked(state):
        return state

    candidates = list(state.get("candidates") or [])
    if not candidates:
        return _no_reachable(state, "no candidate destination available")

    origin = state.get("origin") or {}
    origin_coords = _coords(origin)
    if origin_coords is None:
        return _no_reachable(state, "origin coordinates unavailable for routing")

    prerouted = state.get("prerouted") or {}

    for poi in candidates:
        dest = _coords(poi)
        if dest is None:
            continue

        # Reuse the OSRM route rank_options already fetched for this POI.
        route_data = prerouted.get(str(poi.get("id"))) or gis.get_route(origin_coords, dest)
        if route_data is None:
            # Unroutable candidate — try the next-nearest one.
            continue

        name = _destination_name(poi, dest)
        state["route"] = {
            "destination_poi_id": poi.get("id"),
            "destination_name": name,
            "origin_lat": origin_coords[0],
            "origin_lng": origin_coords[1],
            "dest_lat": dest[0],
            "dest_lng": dest[1],
            # Raw OSRM metrics carried forward for compute_metrics (Req 6.4).
            "osrm_distance_km": route_data.distance_km,
            "osrm_duration_min": route_data.duration_min,
            "points": route_data.points,
            # Carried for assess_safety's capacity check.
            "capacity_current": poi.get("capacity_current"),
            "capacity_max": poi.get("capacity_max"),
        }
        return state

    return _no_reachable(
        state, "no reachable safe destination was found via an OSRM route"
    )


def _no_reachable(state: EvacuationState, reason: str) -> EvacuationState:
    """Mark the request as having no reachable destination (Req 6.8)."""
    state["route"] = None
    state["no_route"] = True
    state["error"] = reason
    errors = list(state.get("errors") or [])
    errors.append(reason)
    state["errors"] = errors
    return state


def _blocked(state: EvacuationState) -> bool:
    """Whether an upstream guard disabled routing for this request."""
    return bool(state.get("no_route")) or bool(state.get("error"))


__all__ = ["route"]
