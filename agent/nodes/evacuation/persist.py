"""Evacuation node 6: ``persist`` (database write, Req 6.5, 6.6).

Final evacuation node. When the pipeline produced a usable route it records a
new row in the ``evacuation_routes`` table so the recommended route can be
surfaced on the mobile disaster map; when no route could be produced it writes
nothing and leaves the structured reason/error in place for the caller.

Write predicate (Req 6.5)
=========================
A row is written **iff** the request was not blocked upstream
(``no_route``/``error`` unset) **and** a usable ``route`` dict with a resolved
distance / ETA is present on the state. If ``validate_origin`` rejected the
origin (Req 6.2) or ``route`` found no reachable Operational candidate
(Req 6.8), this node performs no database write at all — the structured reason
already recorded on ``state['error']`` is preserved untouched.

Resilience (Req 6.6 spirit)
===========================
This node never raises into the graph. All DB access is wrapped: on any write
failure the error is logged and recorded on the state (``persistence_failed``
plus an ``errors`` entry), but the graph still completes and the caller still
receives the computed route metrics.

All DB access goes through ``require_supabase()`` and the write payload is
assembled with ``prepare_for_insert`` (auto-UUID, snake_case, virtual-field
strip) and timestamped with ``get_myr_now_iso()`` — no parallel infrastructure.
"""

from __future__ import annotations

import uuid
from typing import Any

from app.core.logger import logger
from agent.state.evacuation_state import EvacuationState
from app.services.base import (
    get_myr_now_iso,
    prepare_for_insert,
    require_supabase,
)

_EVAC_ROUTES_TABLE = "evacuation_routes"

# Fallback name when the destination POI carried none and geocoding failed.
_DEFAULT_DESTINATION_NAME = "Evacuation destination"


def _blocked(state: EvacuationState) -> bool:
    """Whether an upstream guard disabled routing for this request."""
    return bool(state.get("no_route")) or bool(state.get("error"))


def _record_error(state: EvacuationState, message: str) -> None:
    """Append ``message`` to ``state['errors']`` (creating the list if needed)."""
    errors = list(state.get("errors") or [])
    errors.append(message)
    state["errors"] = errors


def _route_name(route_data: dict[str, Any], safety_level: str | None) -> str:
    """Build a human-readable ``name`` for the route row (NOT NULL column)."""
    dest = route_data.get("destination_name")
    dest_text = dest.strip() if isinstance(dest, str) and dest.strip() else None
    base = dest_text or _DEFAULT_DESTINATION_NAME
    if safety_level:
        return f"Evacuation route to {base} ({safety_level})"
    return f"Evacuation route to {base}"


def persist(state: EvacuationState) -> EvacuationState:
    """Persist the recommended route to ``evacuation_routes`` (Req 6.5, 6.6).

    No database write happens when the request was blocked upstream (invalid
    origin, Req 6.2) or no reachable candidate was found (Req 6.8); in that case
    the structured reason on ``state['error']`` is preserved. Otherwise a new
    ``evacuation_routes`` row is inserted carrying the route geometry (``points``
    JSONB), distance / ETA, origin coordinates, destination identity, and the
    assessed safety level.

    Never raises into the graph: a write failure is logged and recorded on the
    state (``persistence_failed`` + an ``errors`` entry) while the computed
    metrics are still returned to the caller.

    Args:
        state: Evacuation state carrying the chosen ``route`` and its metrics.

    Returns:
        The same ``state``. ``persistence_failed`` is ``False`` on a successful
        write or when the write was correctly skipped (no route); ``True`` on a
        write failure.
    """
    state["persistence_failed"] = False

    # Guard: no route to persist (invalid origin / no reachable candidate).
    if _blocked(state):
        logger.info(
            "evacuation.persist: request has no route (%s); skipping DB write.",
            state.get("error") or "no_route",
        )
        return state

    route_data = state.get("route")
    if not isinstance(route_data, dict):
        logger.info("evacuation.persist: no route data on state; skipping DB write.")
        return state

    # Personal citizen requests are returned to the caller only; writing them
    # would add one user's route to the shared map layer every user sees.
    if state.get("skip_persist"):
        logger.info("evacuation.persist: personal request; skipping DB write.")
        return state

    distance_km = state.get("distance_km")
    eta_minutes = state.get("eta_minutes")
    safety_level = state.get("safety_level")

    # A usable route requires computed metrics; if they are absent treat the
    # request as having produced no route and skip the write (never raise).
    if distance_km is None or eta_minutes is None:
        logger.info(
            "evacuation.persist: route metrics incomplete (distance=%s, eta=%s); "
            "skipping DB write.",
            distance_km,
            eta_minutes,
        )
        return state

    # destination_poi_id is a map_pois FK; OSM destinations ("osm-way-…") have
    # no row there, so only a real UUID is stored.
    dest_poi = route_data.get("destination_poi_id")
    try:
        dest_poi = str(uuid.UUID(str(dest_poi))) if dest_poi else None
    except ValueError:
        dest_poi = None

    payload: dict[str, Any] = prepare_for_insert(
        {
            "name": _route_name(route_data, safety_level),
            "incident_id": state.get("incident_id"),
            "destination_name": route_data.get("destination_name"),
            "destination_poi_id": dest_poi,
            "origin_lat": route_data.get("origin_lat"),
            "origin_lng": route_data.get("origin_lng"),
            "distance_km": distance_km,
            "eta_minutes": eta_minutes,
            "safety_level": safety_level or "Safe",
            "recommendation": state.get("query"),
            "points": route_data.get("points") or [],
            "is_active": True,
            "generated_at": get_myr_now_iso(),
        }
    )

    try:
        client = require_supabase()
        client.table(_EVAC_ROUTES_TABLE).insert(payload).execute()
    except Exception as exc:  # noqa: BLE001 - degrade gracefully, never raise
        logger.error(
            "evacuation.persist: evacuation_routes insert failed: %s",
            exc,
        )
        state["persistence_failed"] = True
        _record_error(state, f"persist: evacuation_routes insert failed: {exc}")
        return state

    logger.info(
        "evacuation.persist: wrote evacuation route %s to destination %r "
        "(distance=%s km, eta=%s min, safety=%s).",
        payload.get("id"),
        payload.get("destination_name"),
        distance_km,
        eta_minutes,
        safety_level,
    )
    return state


__all__ = ["persist"]
