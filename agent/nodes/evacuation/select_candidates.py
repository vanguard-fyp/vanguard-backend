"""Evacuation node 2: ``select_candidates`` (deterministic, no LLM).

Selects candidate evacuation destinations near the origin (Req 6.1):

- category ∈ {Shelter, Hospital}
- status is exactly ``Operational``
- ``capacity_current`` < ``capacity_max`` (spare capacity exists)

The nearby POIs are fetched through ``gis.get_nearby_shelters`` (resilient — it
returns ``[]`` on any DB failure and never raises). That tool pre-filters by a
broader operational-ish status set, so this node re-applies the *strict*
``status == "Operational"`` and capacity predicate required by Req 6.1 in code,
making the predicate the single verifiable gate regardless of the tool's own
filtering.

When the request supplies a preferred area / map input (``state['area']``, or a
preferred-area hint on the query), it is passed to the tool and also enforced
here as a case-insensitive substring match against the POI name/area so the
candidate set is filtered to that area (Req 6.7).

Short-circuits to an empty candidate list when an upstream guard (e.g.
``validate_origin``) marked the request as no-route.

Pure orchestration code: no LLM. The only I/O is the resilient shelter query.
"""

from __future__ import annotations

from typing import Any

from agent.state.evacuation_state import EvacuationState
from agent.tools import gis

# Default search radius (km) for nearby shelters/hospitals.
_DEFAULT_RADIUS_KM = 25.0

_ALLOWED_CATEGORIES = frozenset({"Shelter", "Hospital"})
_REQUIRED_STATUS = "Operational"


def _as_int(value: Any) -> int | None:
    """Coerce a capacity value to int, rejecting bools and non-numeric values."""
    if value is None or isinstance(value, bool):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _preferred_area(state: EvacuationState) -> str | None:
    """Resolve the supplied area / preferred-area filter, if any (Req 6.7)."""
    area = state.get("area")
    if isinstance(area, str) and area.strip():
        return area.strip()
    origin = state.get("origin")
    if isinstance(origin, dict):
        pref = origin.get("preferred_area") or origin.get("area")
        if isinstance(pref, str) and pref.strip():
            return pref.strip()
    return None


def _matches_area(poi: dict[str, Any], needle: str) -> bool:
    """Case-insensitive substring match of ``needle`` against POI name/area."""
    for key in ("name", "area", "district", "address"):
        field = poi.get(key)
        if isinstance(field, str) and needle in field.lower():
            return True
    return False


def _is_candidate(poi: dict[str, Any]) -> bool:
    """The Req 6.1 candidate predicate (category + Operational + spare capacity).

    A POI qualifies iff its category is Shelter or Hospital, its status is
    exactly ``Operational``, and ``capacity_current < capacity_max`` (both
    present and numeric).
    """
    if poi.get("category") not in _ALLOWED_CATEGORIES:
        return False
    if poi.get("status") != _REQUIRED_STATUS:
        return False
    current = _as_int(poi.get("capacity_current"))
    maximum = _as_int(poi.get("capacity_max"))
    if current is None or maximum is None:
        return False
    return current < maximum


def select_candidates(state: EvacuationState) -> EvacuationState:
    """Populate ``state['candidates']`` with Req 6.1-qualifying destinations.

    No-ops (clears candidates) when the request was marked no-route upstream.

    Args:
        state: Evacuation state carrying a validated ``origin``.

    Returns:
        The same ``state`` with ``candidates`` set to the filtered,
        nearest-first list of qualifying POIs (empty on no match or tool error).
    """
    if _blocked(state):
        state.setdefault("candidates", [])
        return state

    origin = state.get("origin") or {}
    lat = float(origin["lat"])
    lng = float(origin["lng"])

    area = _preferred_area(state)
    pois = gis.get_nearby_shelters(lat, lng, _DEFAULT_RADIUS_KM, area=area)

    needle = area.lower() if area else None
    candidates: list[dict[str, Any]] = []
    for poi in pois:
        if not _is_candidate(poi):
            continue
        if needle is not None and not _matches_area(poi, needle):
            continue
        candidates.append(dict(poi))

    state["candidates"] = candidates
    return state


def _blocked(state: EvacuationState) -> bool:
    """Whether an upstream guard disabled routing for this request."""
    return bool(state.get("no_route")) or bool(state.get("error"))


__all__ = ["select_candidates", "_is_candidate"]
