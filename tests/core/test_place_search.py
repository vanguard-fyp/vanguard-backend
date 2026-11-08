"""Map search: Google Places when asked for, OpenStreetMap otherwise or as the fallback."""

from typing import Any

import pytest

from agent.tools import gis
from agent.tools.gis import places
from app.services.geo import geocode_service

GOOGLE_ROW = {
    "id": "google-1", "name": "Hospital Shah Alam", "address": "Persiaran Kayangan, Shah Alam",
    "display_name": "Hospital Shah Alam, Persiaran Kayangan, Shah Alam", "type": "hospital",
    "kind_label": "Hospital", "lat": 3.07, "lng": 101.49, "source": "Google",
}
OSM_ROW = {
    "id": "node1", "name": "Hospital Shah Alam", "address": "Shah Alam", "display_name": "Hospital Shah Alam, Shah Alam",
    "type": "hospital", "lat": 3.08, "lng": 101.60,
}


@pytest.fixture
def calls(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    state: dict[str, Any] = {"google": [GOOGLE_ROW], "google_calls": 0, "osm_calls": 0}

    def fake_google(q: str, limit: int) -> list[dict[str, Any]]:
        state["google_calls"] += 1
        return state["google"]

    def fake_osm(q: str, limit: int) -> list[dict[str, Any]]:
        state["osm_calls"] += 1
        return [dict(OSM_ROW)]

    monkeypatch.setattr(gis, "search_text", fake_google)
    monkeypatch.setattr(geocode_service, "_photon_search", fake_osm)
    monkeypatch.setattr(geocode_service, "_area_rows", lambda: [])
    return state


def test_google_results_are_used_and_keep_their_label(calls: dict[str, Any]) -> None:
    rows = geocode_service.search_places("hospital shah alam", use_google=True)
    assert [r["id"] for r in rows] == ["google-1"]
    assert rows[0]["kind_label"] == "Hospital" and rows[0]["source"] == "Google"
    assert calls["osm_calls"] == 0


def test_falls_back_to_openstreetmap_when_google_finds_nothing(calls: dict[str, Any]) -> None:
    calls["google"] = []
    rows = geocode_service.search_places("hospital shah alam", use_google=True)
    assert [r["id"] for r in rows] == ["node1"]


def test_google_is_not_billed_unless_asked_for(calls: dict[str, Any]) -> None:
    rows = geocode_service.search_places("hospital shah alam")
    assert [r["id"] for r in rows] == ["node1"]
    assert calls["google_calls"] == 0


def test_results_outside_malaysia_are_dropped(calls: dict[str, Any]) -> None:
    calls["google"] = [{**GOOGLE_ROW, "lat": 1.29, "lng": 103.85 + 20}]
    rows = geocode_service.search_places("hospital shah alam", use_google=True)
    assert all(r["id"] != "google-1" for r in rows)


def test_openstreetmap_only_answers_when_google_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    used: list[str] = []

    def google_down(*_: Any) -> list[dict[str, Any]]:
        used.append("google")
        raise RuntimeError("quota exceeded")

    def overpass(*_: Any) -> list[dict[str, Any]]:
        used.append("overpass")
        return [{"name": "Klinik OSM", "lat": 3.91, "lng": 102.51}]

    monkeypatch.setattr(places, "_PROVIDERS", {"google": (google_down, lambda: True), "overpass": (overpass, lambda: True)})
    monkeypatch.setattr(places, "_order", lambda: ["google", "overpass"])
    rows = places.get_places(3.91, 102.51, 5, services=True)
    assert used == ["google", "overpass"]
    assert [r["name"] for r in rows] == ["Klinik OSM"]


def test_google_answering_means_openstreetmap_is_never_called(monkeypatch: pytest.MonkeyPatch) -> None:
    used: list[str] = []

    def google(*_: Any) -> list[dict[str, Any]]:
        used.append("google")
        return [{"name": "Klinik Google", "lat": 3.92, "lng": 102.52}]

    def overpass(*_: Any) -> list[dict[str, Any]]:
        used.append("overpass")
        return []

    monkeypatch.setattr(places, "_PROVIDERS", {"google": (google, lambda: True), "overpass": (overpass, lambda: True)})
    monkeypatch.setattr(places, "_order", lambda: ["google", "overpass"])
    rows = places.get_places(3.92, 102.52, 5, services=True)
    assert used == ["google"] and [r["name"] for r in rows] == ["Klinik Google"]
