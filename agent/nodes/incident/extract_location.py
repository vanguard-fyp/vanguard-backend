"""Incident node 4: ``extract_location`` (LLM reasoning + code validation).

The LLM extracts a free-text place string (and, where possible, the state and
district) from the report; ``gis.geocode`` then resolves it to ``lat``/``lng``
and a display name (Req 1.5). Code validates the coordinate ranges
(``lat ∈ [-90, 90]``, ``lng ∈ [-180, 180]``). When only part of the location can
be resolved, the resolved fields are persisted and the incident is routed to
``pending-review`` (Req 1.6).

Importability (Req 1.14): the LLM factory is imported lazily inside the function
body and only invoked at runtime, so this module imports without an API key.
``gis.geocode`` is already resilient (returns ``None`` on failure) and is only
called at runtime.
"""

from __future__ import annotations

from typing import Any

from app.core.logger import logger
from agent.nodes.incident.validate import extract_report_text
from agent.state.incident_state import IncidentState

__all__ = ["extract_location"]

LAT_MIN, LAT_MAX = -90.0, 90.0
LNG_MIN, LNG_MAX = -180.0, 180.0

_LOCATION_PROMPT = (
    "You are a geolocation extraction assistant for an emergency response "
    "system. From the incident report below, extract the most specific place "
    "mentioned so it can be geocoded.\n"
    "Return a 'place' string suitable for a geocoder (include city/area and, if "
    "known, the state/country). Also return 'state' and 'district' when they are "
    "stated or can be confidently inferred, otherwise leave them empty.\n\n"
    "Incident report:\n{report}\n"
)


def _valid_lat(value: object) -> float | None:
    """Return ``value`` as a float if a valid latitude, else ``None``."""
    try:
        lat = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    return lat if LAT_MIN <= lat <= LAT_MAX else None


def _valid_lng(value: object) -> float | None:
    """Return ``value`` as a float if a valid longitude, else ``None``."""
    try:
        lng = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    return lng if LNG_MIN <= lng <= LNG_MAX else None


def _extract_place_with_llm(report_text: str) -> tuple[str, str | None, str | None]:
    """Ask the LLM for (place, state, district). Returns empties on failure."""
    try:
        from pydantic import BaseModel, Field

        from agent.models.llm import generate_structured

        class _Place(BaseModel):
            place: str = Field(default="")
            state: str = Field(default="")
            district: str = Field(default="")

        prompt = _LOCATION_PROMPT.format(report=report_text)
        result = generate_structured(prompt, _Place)
        place = (getattr(result, "place", "") or "").strip()
        state_name = (getattr(result, "state", "") or "").strip() or None
        district = (getattr(result, "district", "") or "").strip() or None
        return place, state_name, district
    except Exception as exc:  # noqa: BLE001 — never leak LLM errors into the graph
        logger.warning("extract_location: LLM place extraction failed: %s", exc)
        return "", None, None


def _derive_region(display_name: str) -> tuple[str | None, str | None]:
    """Best-effort state/district derivation from a geocoder display name.

    Nominatim display names are comma-separated from most to least specific,
    e.g. ``"Kuantan, Pahang, Malaysia"``. We take the first segment as a
    district hint and the second-from-last (before the country) as a state hint.
    Returns ``(state, district)`` with either possibly ``None``.
    """
    parts = [p.strip() for p in (display_name or "").split(",") if p.strip()]
    if not parts:
        return None, None
    district = parts[0] if len(parts) >= 2 else None
    # Second-to-last segment is typically the state/region (last is country).
    state_name = parts[-2] if len(parts) >= 2 else None
    return state_name, district


def extract_location(state: IncidentState) -> IncidentState:
    """Extract and geocode the incident location (Req 1.5, 1.6).

    Skips work if an upstream node rejected the input. Uses the LLM for the
    place string, ``gis.geocode`` for coordinates, and code to validate ranges
    and derive state/district. Partial resolution persists what was resolved and
    routes to ``pending-review`` (Req 1.6).

    Args:
        state: Incident state carrying ``raw_input``.

    Returns:
        The same ``state`` with ``location`` populated with any resolved fields;
        ``status='pending-review'`` when the location is only partially resolved.
    """
    if state.get("status") in {"pending", "rejected"}:
        return state

    report_text = extract_report_text(state.get("raw_input"))
    place, llm_state, llm_district = _extract_place_with_llm(report_text)

    location: dict[str, Any] = dict(state.get("location") or {})
    partial = False

    if not place:
        # Nothing to geocode — record whatever region hints the LLM gave.
        if llm_state is not None:
            location["state"] = llm_state
        if llm_district is not None:
            location["district"] = llm_district
        state["location"] = location
        state["status"] = "pending-review"
        return state

    # Resolve coordinates via the resilient geocoder tool (runtime-only call).
    try:
        from agent.tools.gis import geocode

        geo = geocode(place)
    except Exception as exc:  # noqa: BLE001 — geocode is resilient, but be safe
        logger.warning("extract_location: geocode raised for %r: %s", place, exc)
        geo = None

    if geo is None:
        # No coordinates; keep any region hints and flag for review.
        if llm_state is not None:
            location["state"] = llm_state
        if llm_district is not None:
            location["district"] = llm_district
        state["location"] = location
        state["status"] = "pending-review"
        return state

    lat = _valid_lat(geo.lat)
    lng = _valid_lng(geo.lng)

    if lat is not None:
        location["lat"] = lat
    else:
        partial = True
    if lng is not None:
        location["lng"] = lng
    else:
        partial = True

    derived_state, derived_district = _derive_region(geo.display_name)
    resolved_state = llm_state or derived_state
    resolved_district = llm_district or derived_district
    if resolved_state is not None:
        location["state"] = resolved_state
    else:
        partial = True
    if resolved_district is not None:
        location["district"] = resolved_district
    else:
        partial = True

    state["location"] = location
    if partial:
        state["status"] = "pending-review"
    return state
