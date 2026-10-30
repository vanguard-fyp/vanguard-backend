"""Official MET warnings (data.gov.my) parsed and matched to predictions as context only."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

import pytest

from app.services.intelligence import official_warnings as ow

FIXTURES = Path(__file__).parent / "fixtures"
# The feed as served on 2026-10-30 (thunderstorm warning valid 17:00-21:00).
WARNINGS = json.loads((FIXTURES / "datagovmy_warnings_2026-10-30.json").read_text(encoding="utf-8"))
NAMES = {s: set(d) for s, d in json.loads((FIXTURES / "district_names.json").read_text(encoding="utf-8")).items()}
DURING = datetime(2026, 10, 30, 18, 0)
AFTER = datetime(2026, 10, 30, 22, 0)


@pytest.fixture()
def real_names(monkeypatch):
    monkeypatch.setattr(ow, "_districts_by_state", lambda: NAMES)


def _storm_text() -> str:
    return next(w["text_en"] for w in WARNINGS if w["warning_issue"]["title_en"] == "Thunderstorms Warning")


def test_land_warning_areas_are_parsed_against_real_district_names():
    areas = ow.parse_areas(_storm_text(), NAMES)
    assert ("pahang", "kuantan") in areas and ("pahang", "temerloh") not in areas  # only the listed districts
    assert ("perak", "larut matang") in areas  # "Larut Matang" == "Larut & Matang"
    assert ("melaka", None) in areas and ("kuala lumpur", None) in areas  # whole states
    assert ("sarawak", "sibu") in areas  # "Sibu (Selangau and Kanowit)": Sarawak areas are divisions
    assert {("sabah", "keningau"), ("sabah", "kota kinabalu"), ("sabah", "telupid"), ("sabah", "tawau")} <= areas
    assert ("sabah", "sandakan") not in areas  # only Telupid was named in Sandakan division
    assert len(areas) == 74


def test_sea_only_and_no_advisory_warnings_name_no_land_areas():
    sea = next(w for w in WARNINGS if w["warning_issue"]["title_en"].startswith("Strong Winds"))
    assert ow.parse_areas(sea["text_en"], NAMES) == set()
    assert ow.relevant_families("No Advisory") == set()
    assert ow.relevant_families("Thunderstorms Warning") >= {"flood", "flash_flood", "landslide", "storm"}
    assert ow.relevant_families("Continuous Rain Warning (Severe)") == {"flood", "flash_flood", "landslide"}


def test_matching_prediction_gets_the_warning_without_score_change(real_names):
    row = {"hazard_type": "Flood", "state": "Pahang", "district": "Kuantan", "hazard_score": 70,
           "signals": {"districts_affected": ["Kuantan", "Temerloh"]}}
    ow.attach([row], DURING, WARNINGS)
    [w] = row["official_warnings"]
    assert w["title"] == "Thunderstorms Warning" and w["districts"] == ["Kuantan"] and w["scope"] == "district"
    assert w["source"] == ow.SOURCE and w["valid_to"] == "2026-10-30T21:00:00"
    assert row["hazard_score"] == 70  # context only


def test_no_match_for_other_district_hazard_or_expired_warning(real_names):
    other = {"hazard_type": "Flood", "state": "Pahang", "district": "Temerloh", "signals": {}}
    haze = {"hazard_type": "Haze", "state": "Pahang", "district": "Kuantan", "signals": {}}
    later = {"hazard_type": "Flood", "state": "Pahang", "district": "Kuantan", "signals": {}}
    ow.attach([other, haze], DURING, WARNINGS)
    ow.attach([later], AFTER, WARNINGS)
    assert other["official_warnings"] == [] and haze["official_warnings"] == [] and later["official_warnings"] == []


def test_whole_state_warning_matches_any_district(real_names):
    row = {"hazard_type": "Flash Flood", "state": "Melaka", "district": "Jasin", "signals": {}}
    ow.attach([row], DURING, WARNINGS)
    assert row["official_warnings"][0]["scope"] == "state" and row["official_warnings"][0]["districts"] is None


def test_feed_down_is_unknown_not_none(monkeypatch, real_names):
    monkeypatch.setattr(ow, "_fetch", lambda: None)
    row = {"hazard_type": "Flood", "state": "Pahang", "district": "Kuantan", "signals": {}}
    ow.attach([row], DURING)
    assert row["official_warnings"] is None
