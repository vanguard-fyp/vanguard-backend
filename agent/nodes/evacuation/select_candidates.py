"""Evacuation node 2: ``select_candidates`` (deterministic, no LLM).

Selects real-world candidate destinations near the origin (``gis.get_places``:
Google Places → Geoapify → Overpass): evacuation centres / community halls, hospitals,
clinics and pharmacies — the same places the citizen sees on the mobile map.
(The officer-managed ``map_pois`` table is no longer used here.)

Candidate predicate (``_is_candidate``):

- category ∈ {Shelter, Hospital, Clinic, Pharmacy}
- usable coordinates
- not known to be full (OSM rarely carries capacity; when it does and a
  current occupancy is known, a full place is excluded)

OSM has no live open/closed status, so ranking (``rank_options``) and the
reasons shown to the citizen say so (e.g. "check it is opened as a relief
centre").

The search starts at ``_RADIUS_KM`` and widens to ``_WIDE_RADIUS_KM`` when too
few places are found. When the request supplies a preferred area / map input
(``state['area']``, or a preferred-area hint on the origin), candidates are
filtered to it by a case-insensitive substring match on name / address (Req 6.7).

Short-circuits to an empty candidate list when an upstream guard (e.g.
``validate_origin``) marked the request as no-route.
"""

from __future__ import annotations

from typing import Any

from agent.state.evacuation_state import EvacuationState
from agent.tools import gis

_RADIUS_KM = 10.0
_WIDE_RADIUS_KM = 25.0
_MIN_CANDIDATES = 3

_ALLOWED_CATEGORIES = frozenset({"Shelter", "Hospital", "Clinic", "Pharmacy"})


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
    """Case-insensitive substring match of the area on the POI's text fields."""
    for key in ("name", "address", "district", "area"):
        value = poi.get(key)
        if isinstance(value, str) and needle in value.lower():
            return True
    return False


def _is_candidate(poi: dict[str, Any]) -> bool:
    """Usable destination: allowed category, coordinates, and not known-full."""
    if poi.get("category") not in _ALLOWED_CATEGORIES:
        return False
    if poi.get("lat") is None or poi.get("lng") is None:
        return False
    current = _as_int(poi.get("capacity_current"))
    maximum = _as_int(poi.get("capacity_max"))
    if current is not None and maximum is not None and current >= maximum:
        return False
    return True


def select_candidates(state: EvacuationState) -> EvacuationState:
    """Populate ``state['candidates']`` with nearby real-world destinations.

    Args:
        state: Evacuation state carrying a validated ``origin``.

    Returns:
        The same ``state`` with ``candidates`` set to the filtered,
        nearest-first list of places (empty on no match or lookup failure).
    """
    if _blocked(state):
        state.setdefault("candidates", [])
        return state

    origin = state.get("origin") or {}
    lat = float(origin["lat"])
    lng = float(origin["lng"])

    area = _preferred_area(state)
    needle = area.lower() if area else None

    def _filter(pois: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return [
            dict(p)
            for p in pois
            if _is_candidate(p) and (needle is None or _matches_area(p, needle))
        ]

    candidates = _filter(gis.get_places(lat, lng, _RADIUS_KM))
    if len(candidates) < _MIN_CANDIDATES:
        candidates = _filter(gis.get_places(lat, lng, _WIDE_RADIUS_KM))

    state["candidates"] = candidates
    return state


def _blocked(state: EvacuationState) -> bool:
    """Whether an upstream guard disabled routing for this request."""
    return bool(state.get("no_route")) or bool(state.get("error"))


__all__ = ["select_candidates"]
