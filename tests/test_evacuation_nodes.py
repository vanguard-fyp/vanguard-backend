"""Unit + property tests for the evacuation route nodes (no network / no DB).

Validates: Requirements 6.1, 6.2, 6.4, 6.7

These tests exercise the pure/deterministic evacuation nodes and the
candidate-selection predicate. ``select_candidates`` is driven with a
monkeypatched ``gis.get_nearby_shelters`` so no Supabase, OSRM, Nominatim, or
Gemini call is ever made. ``compute_metrics`` runs against a hand-built route
dict. Importing the nodes performs no network or credential access.
"""

from __future__ import annotations

from typing import Any

from hypothesis import given
from hypothesis import strategies as st

from agent.nodes.evacuation import (
    compute_metrics,
    select_candidates,
    validate_origin,
)
from agent.nodes.evacuation.select_candidates import _is_candidate
from agent.state.evacuation_state import EvacuationState

# ---------------------------------------------------------------------------
# validate_origin (Req 6.2)
# ---------------------------------------------------------------------------


def test_validate_origin_rejects_latitude_out_of_range() -> None:
    state: EvacuationState = {"origin": {"lat": 200, "lng": 10}}
    result = validate_origin(state)

    assert result.get("no_route") is True
    assert result.get("error")
    assert "latitude" in result["error"]


def test_validate_origin_rejects_longitude_out_of_range() -> None:
    state: EvacuationState = {"origin": {"lat": 10, "lng": 500}}
    result = validate_origin(state)

    assert result.get("no_route") is True
    assert "longitude" in result["error"]


def test_validate_origin_rejects_missing_origin() -> None:
    state: EvacuationState = {}
    result = validate_origin(state)

    assert result.get("no_route") is True
    assert result.get("error")


def test_validate_origin_accepts_valid_origin() -> None:
    state: EvacuationState = {"origin": {"lat": 3.14, "lng": 101.68}}
    result = validate_origin(state)

    assert not result.get("no_route")
    assert not result.get("error")


@given(
    lat=st.floats(min_value=-90, max_value=90, allow_nan=False),
    lng=st.floats(min_value=-180, max_value=180, allow_nan=False),
)
def test_validate_origin_accepts_all_in_range(lat: float, lng: float) -> None:
    result = validate_origin({"origin": {"lat": lat, "lng": lng}})
    assert not result.get("no_route")
    assert not result.get("error")


# ---------------------------------------------------------------------------
# select_candidates (Req 6.7) — real-world OSM places via a monkeypatched
# gis.get_places, no network
# ---------------------------------------------------------------------------


def _poi(**overrides: Any) -> dict[str, Any]:
    base = {
        "id": "osm-way-1",
        "name": "Dewan Orang Ramai",
        "category": "Shelter",
        "kind": "Community hall",
        "capacity_current": None,
        "capacity_max": None,
        "lat": 3.15,
        "lng": 101.70,
        "source": "osm",
    }
    base.update(overrides)
    return base


def test_select_candidates_keeps_usable_osm_places(monkeypatch) -> None:
    fake_pois = [
        _poi(id="hall"),  # kept
        _poi(id="hospital", category="Hospital"),  # kept
        _poi(id="clinic", category="Clinic"),  # kept
        _poi(id="pharmacy", category="Pharmacy"),  # kept
        _poi(id="full", capacity_current=100, capacity_max=100),  # dropped (known full)
        _poi(id="no-coords", lat=None),  # dropped (cannot route)
        _poi(id="police", category="Police"),  # dropped (category)
    ]
    monkeypatch.setattr("agent.tools.gis.get_places", lambda *a, **k: list(fake_pois))

    state: EvacuationState = {"origin": {"lat": 3.14, "lng": 101.68}}
    result = select_candidates(state)

    assert {c["id"] for c in result["candidates"]} == {"hall", "hospital", "clinic", "pharmacy"}


def test_select_candidates_widens_search_when_few_places(monkeypatch) -> None:
    radii: list[float] = []

    def fake(lat, lng, radius_km):  # noqa: ANN001
        radii.append(radius_km)
        return [_poi(id=f"p{i}") for i in range(1 if radius_km < 20 else 4)]

    monkeypatch.setattr("agent.tools.gis.get_places", fake)
    result = select_candidates({"origin": {"lat": 3.14, "lng": 101.68}})

    assert radii == [10.0, 25.0]
    assert len(result["candidates"]) == 4


def test_select_candidates_applies_area_filter(monkeypatch) -> None:
    fake_pois = [
        _poi(id="in-area", name="Dewan Bangsar"),
        _poi(id="out-area", name="Dewan Cheras", address="Jalan Cheras"),
        _poi(id="in-address", name="Balai Raya", address="Jalan Bangsar Utama"),
    ]
    monkeypatch.setattr("agent.tools.gis.get_places", lambda *a, **k: list(fake_pois))

    state: EvacuationState = {"origin": {"lat": 3.14, "lng": 101.68}, "area": "Bangsar"}
    result = select_candidates(state)

    assert {c["id"] for c in result["candidates"]} == {"in-area", "in-address"}


def test_select_candidates_noops_when_blocked(monkeypatch) -> None:
    called = {"hit": False}

    def spy(*a, **k):  # noqa: ANN002, ANN003
        called["hit"] = True
        return []

    monkeypatch.setattr("agent.tools.gis.get_places", spy)

    state: EvacuationState = {
        "origin": {"lat": 3.14, "lng": 101.68},
        "no_route": True,
        "error": "invalid origin",
    }
    result = select_candidates(state)

    assert result["candidates"] == []
    assert called["hit"] is False


# --- Candidate predicate ------------------------------------------------------


@given(
    category=st.sampled_from(["Shelter", "Hospital", "Clinic", "Pharmacy", "Police", "Fire & Rescue"]),
    current=st.one_of(st.none(), st.integers(min_value=0, max_value=200)),
    maximum=st.one_of(st.none(), st.integers(min_value=0, max_value=200)),
)
def test_is_candidate_predicate_holds(category: str, current: int | None, maximum: int | None) -> None:
    poi = {"category": category, "capacity_current": current, "capacity_max": maximum, "lat": 3.1, "lng": 101.6}
    known_full = current is not None and maximum is not None and current >= maximum
    expected = category in {"Shelter", "Hospital", "Clinic", "Pharmacy"} and not known_full
    assert _is_candidate(poi) is expected


# ---------------------------------------------------------------------------
# compute_metrics (Req 6.4) — hand-built OSRM route dict, no network
# ---------------------------------------------------------------------------


def test_compute_metrics_from_osrm_route_dict() -> None:
    state: EvacuationState = {
        "origin": {"lat": 3.14, "lng": 101.68},
        "route": {
            "osrm_distance_km": 12.5,
            "osrm_duration_min": 18.6,
            "points": [[101.68, 3.14], [101.70, 3.15]],
        },
    }
    result = compute_metrics(state)

    assert isinstance(result["distance_km"], float)
    assert result["distance_km"] == 12.5
    assert isinstance(result["eta_minutes"], int)
    assert result["eta_minutes"] == 19  # 18.6 rounds to 19


def test_compute_metrics_sub_minute_duration_rounds_up_to_one() -> None:
    state: EvacuationState = {
        "route": {"osrm_distance_km": 0.2, "osrm_duration_min": 0.4}
    }
    result = compute_metrics(state)

    assert result["eta_minutes"] == 1


def test_compute_metrics_noops_when_blocked() -> None:
    state: EvacuationState = {
        "no_route": True,
        "route": {"osrm_distance_km": 5.0, "osrm_duration_min": 10.0},
    }
    result = compute_metrics(state)

    assert "distance_km" not in result
    assert "eta_minutes" not in result


@given(
    distance=st.floats(min_value=0, max_value=5000, allow_nan=False),
    duration=st.floats(min_value=0, max_value=10000, allow_nan=False),
)
def test_compute_metrics_types_and_bounds(distance: float, duration: float) -> None:
    state: EvacuationState = {
        "route": {"osrm_distance_km": distance, "osrm_duration_min": duration}
    }
    result = compute_metrics(state)

    assert isinstance(result["distance_km"], float)
    assert result["distance_km"] >= 0.0
    assert isinstance(result["eta_minutes"], int)
    assert result["eta_minutes"] >= 0
