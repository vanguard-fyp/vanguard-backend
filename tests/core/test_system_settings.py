"""Runtime operational thresholds (System Administration)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

import app.main
from app.core.security import get_current_user
from app.services.system import settings_service as ss
from tests.conftest import OFFICER_ID

ADMIN = {"id": "88888888-8888-4888-8888-888888888888", "name": "Admin", "role": "NADMA Lead Officer", "agency": "NADMA"}
OFFICER = {"id": OFFICER_ID, "name": "Officer A", "role": "Disaster Management Officer", "agency": "NADMA"}


@pytest.fixture()
def client(fake_db, monkeypatch):
    # Read the fake table instead of the conftest "no overrides" stub.
    monkeypatch.setattr(ss, "_load_rows", lambda: {r["key"]: r for r in fake_db.tables.get(ss.TABLE, [])})
    ss.clear_cache()

    def as_user(user):
        app.main.app.dependency_overrides[get_current_user] = lambda: user
        return TestClient(app.main.app)

    yield as_user
    app.main.app.dependency_overrides.clear()


def test_defaults_are_the_values_the_code_used_before():
    assert ss.setting("PREDICTION_SCORE_THRESHOLD") == 55
    assert ss.setting("RAINFALL_HEAVY_MM_24H") == 60.0
    assert ss.setting("STALE_ASSESSMENT_HOURS") == 6
    assert ss.haze_pm25_threshold() == 35.5


def test_admin_change_applies_records_who_and_resets(client, fake_db):
    r = client(ADMIN).put("/api/v1/system/settings/PREDICTION_SCORE_THRESHOLD", json={"value": 70})
    assert r.status_code == 200, r.text
    assert r.json()["value"] == 70 and r.json()["is_default"] is False and r.json()["updated_at"]
    assert ss.setting("PREDICTION_SCORE_THRESHOLD") == 70
    assert fake_db.tables[ss.TABLE][0]["updated_by"] == ADMIN["id"]

    r = client(ADMIN).delete("/api/v1/system/settings/PREDICTION_SCORE_THRESHOLD")
    assert r.json()["is_default"] is True and ss.setting("PREDICTION_SCORE_THRESHOLD") == 55


def test_bounds_and_permissions(client):
    assert client(ADMIN).put("/api/v1/system/settings/PREDICTION_SCORE_THRESHOLD", json={"value": 0}).status_code == 422
    assert client(ADMIN).put("/api/v1/system/settings/HAZE_AQI_TRIGGER", json={"value": 120}).status_code == 422
    assert client(ADMIN).put("/api/v1/system/settings/NOPE", json={"value": 1}).status_code == 404
    assert client(OFFICER).put("/api/v1/system/settings/WIND_SEVERE_KMH", json={"value": 80}).status_code == 403
    listing = client(OFFICER).get("/api/v1/system/settings").json()  # officers can read
    assert {i["key"] for i in listing["items"]} >= {"WIND_SEVERE_KMH", "DUP_WINDOW_HOURS"}


def test_haze_trigger_moves_the_haze_signal(client):
    from app.services.intelligence.prediction_service import haze_signal

    now = datetime(2026, 10, 13, 12, tzinfo=timezone(timedelta(hours=8)))
    times = [(now + timedelta(hours=h - 24)).strftime("%Y-%m-%dT%H:00") for h in range(96)]
    series = [45.0] * 96  # AQI ~124: unhealthy for sensitive groups, not "unhealthy"
    assert haze_signal(times, series, now)["hours_until_exceed"] == 0
    client(ADMIN).put("/api/v1/system/settings/HAZE_AQI_TRIGGER", json={"value": 151})
    assert haze_signal(times, series, now)["hours_until_exceed"] is None


def test_heavy_rain_setting_changes_the_flood_trend(client):
    from app.services.intelligence import hazard_evidence as hz
    from agent.tools.weather.get_forecast import HourlyPrecipitation

    precip = HourlyPrecipitation(times=[f"t{h}" for h in range(72)], precip_mm=[2.5] * 72, timezone="x",
                                 retrieved_at="x", source_url="x", latitude=0, longitude=0)
    inputs = hz.HazardInputs(family="flood", precip=precip)
    before = {s.hour_offset: s.growth for s in hz.trajectory("flood", inputs)[0]}
    client(ADMIN).put("/api/v1/system/settings/RAINFALL_HEAVY_MM_24H", json={"value": 120})
    after = {s.hour_offset: s.growth for s in hz.trajectory("flood", inputs)[0]}
    assert before[12] == 1.5 and after[12] == 1.25  # 30 mm against 60 vs 120 mm
