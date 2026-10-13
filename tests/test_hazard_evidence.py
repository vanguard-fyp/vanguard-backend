"""Hazard-specific evidence and trajectories (exposure-v2)."""

from __future__ import annotations

import app.main  # noqa: F401 — load every module so the fixture can patch them
from agent.tools.weather.hazard_data import HourlyConditions, RiverDischarge
from app.services.intelligence import deterministic as det
from app.services.intelligence import hazard_evidence as hz
from app.services.intelligence import pipeline
from tests.conftest import INCIDENT_ID, FLOOD_TYPE_ID

NOW = "2026-10-13T12:00"


def _pm25(values_after_now: list[float], before: float = 40.0) -> dict:
    """24 h of history at ``before`` µg/m³, then the given hourly values from NOW."""
    times = [f"2026-10-12T{h:02d}:00" for h in range(12, 24)] + [f"2026-10-13T{h:02d}:00" for h in range(12)]
    times += [f"2026-10-13T{h:02d}:00" if h < 24 else f"2026-10-14T{h - 24:02d}:00" for h in range(12, 12 + len(values_after_now))]
    return {"times": times, "pm2_5": [before] * 24 + values_after_now}


def _conditions(gusts: list[float], rh: float = 80.0, temp: float = 28.0) -> HourlyConditions:
    n = len(gusts)
    return HourlyConditions(
        times=[f"t{h}" for h in range(n)], wind_kmh=[g / 2 for g in gusts], gust_kmh=gusts,
        humidity_pct=[rh] * n, temperature_c=[temp] * n, precip_mm=[0.0] * n,
        past_7d_rain_mm=3.0, retrieved_at="2026-10-13T04:00:00+00:00",
    )


def test_family_mapping():
    assert hz.hazard_family("Flash Flood") == "flood"
    assert hz.hazard_family("Haze") == "haze"
    assert hz.hazard_family("Forest Fire / Wildfire") == "fire"
    assert hz.hazard_family("Tropical Cyclone") == "storm"
    assert hz.hazard_family("Earthquake") == "earthquake"
    assert hz.hazard_family("Something new") == "other"


def test_haze_trend_follows_aqi_up_and_down():
    rising = _pm25([80.0] * 96)  # mean climbs from 40 toward 80 µg/m³
    steps, driver, reason = hz.trajectory("haze", hz.HazardInputs(family="haze", pm25=rising), NOW)
    assert reason is None and "AQI" in driver
    by_h = {s.hour_offset: s for s in steps}
    assert by_h[0].growth == 1.0
    assert by_h[24].growth > by_h[6].growth > 1.0
    assert "AQI" in by_h[24].note

    clearing = _pm25([5.0] * 96, before=120.0)
    steps, _, _ = hz.trajectory("haze", hz.HazardInputs(family="haze", pm25=clearing), NOW)
    assert {s.hour_offset: s for s in steps}[24].growth < 1.0  # air clears → exposure falls


def test_flood_uses_river_discharge_when_rain_is_light():
    river = RiverDischarge(
        dates=[f"2026-10-{d:02d}" for d in range(6, 21)],
        discharge_m3s=[100.0] * 7 + [100.0, 150.0, 220.0, 220.0, 200.0, 180.0, 150.0, 120.0],
        today_index=7, retrieved_at="x",
    )
    inputs = hz.HazardInputs(family="flood", river=river)
    steps, driver, _ = hz.trajectory("flood", inputs)
    by_h = {s.hour_offset: s for s in steps}
    assert "river discharge" in driver
    assert by_h[24].growth == 1.5 and "1.5× today" in by_h[24].note
    assert by_h[48].growth == 2.0  # capped at doubling
    obs = hz.observations("flood", inputs)
    assert obs["river_discharge"]["peak_vs_today"] == 2.2
    assert [c.code for c in hz.access_constraints("flood", obs)] == ["RIVER_RISING"]


def test_storm_counts_damaging_gust_hours():
    inputs = hz.HazardInputs(family="storm", conditions=_conditions([90.0] * 6 + [20.0] * 66))
    steps, driver, _ = hz.trajectory("storm", inputs)
    by_h = {s.hour_offset: s for s in steps}
    assert "gusts" in driver
    assert by_h[6].growth == 1.5  # 6 of 12 h needed to double
    obs = hz.observations("storm", inputs)
    assert hz.weather_condition_text("storm", obs).startswith("Storm-force gusts")


def test_earthquake_explains_why_there_is_no_trend():
    steps, driver, reason = hz.trajectory("earthquake", hz.HazardInputs(family="earthquake"))
    assert steps == [] and driver is None and "aftershock" in reason
    block = det.build_hazard_forecast(hazard="Earthquake", exposed_now=1000, district_population=5000,
                                      steps=steps, driver=driver, unavailable_reason=reason, family="earthquake")
    assert block.status == "unavailable" and "aftershock" in block.note


def test_haze_assessment_fetches_air_quality_and_projects_a_trend(fake_db, externals, monkeypatch):
    fake_db.tables["disaster_types"] = [{"id": FLOOD_TYPE_ID, "name": "Haze"}]
    inc = fake_db.tables["incidents"][0]
    inc["title"] = "Haze over Kota Bharu"
    inc["affected_population"] = 5000
    inc["field_verification"] = {}
    monkeypatch.setattr(hz, "_now_key", lambda: NOW)
    externals["pm25"] = _pm25([90.0] * 96)
    seen = {}

    from agent.models import llm

    original = llm.generate_structured

    def capture(prompt, schema, **kw):
        seen["prompt"] = prompt
        return original(prompt, schema, **kw)

    monkeypatch.setattr("agent.models.llm.generate_structured", capture)
    model, _ = pipeline.request_assessment(INCIDENT_ID, trigger="manual_reassess")
    result = pipeline.run_assessment(model.id)

    assert result.forecast["status"] == "ok"
    assert result.forecast["hazard_family"] == "haze"
    assert result.forecast["points"][-1]["estimated_exposed_population"] > 5000
    keys = {e["key"]: e["status"] for e in result.evidence}
    assert keys["air_quality"] == "available"
    assert "weather_forecast" not in keys  # rainfall is not fetched for haze
    assert '"air_quality"' in seen["prompt"] and "aqi_now" in seen["prompt"]
    assert result.scoring["inputs_used"]["weather_condition"].startswith("Haze, AQI")


# --------------------------------------------------------------------------- predictions
def test_prediction_corroboration_is_hazard_specific():
    storm = hz.HazardInputs(family="storm", conditions=_conditions([100.0] * 3 + [20.0] * 69))
    factor, label, signals = hz.corroboration_factor("storm", storm)
    assert signals["max_gust_kmh"] == 100.0 and "gust" in label
    assert factor == 0.75  # (100 − 40) / (120 − 40)

    dry = hz.HazardInputs(family="fire", conditions=_conditions([10.0] * 72, rh=40.0, temp=33.0))
    factor, _, signals = hz.corroboration_factor("fire", dry)
    assert signals["hot_dry_hours"] == 72 and factor == 1.0


def test_earthquake_score_is_not_penalised_for_missing_weather():
    from agent.nodes.incident.predict_emerging import compute_hazard_score

    common = dict(alert_level="Orange", distance_km=10, radius_km=50, population=500_000,
                  rain_24h_mm=0.0, gdacs_affected=None)
    with_weather_slot, _ = compute_hazard_score(**common)
    rescaled, _ = compute_hazard_score(**common, weather_applicable=False)
    assert rescaled > with_weather_slot
    corr = hz.prediction_corroboration("earthquake", 3.1, 101.6)
    assert corr["applicable"] is False and corr["evidence"] == []


def test_rule_advisory_names_the_measurement_and_hazard_precaution():
    from agent.nodes.incident.predict_emerging import _rule_advisory

    text = _rule_advisory({"hazard_type": "Haze", "district": "Kuching", "state": "Sarawak",
                           "population": 700000, "projected_within_hours": 12.0,
                           "peak_aqi": 172, "aqi_category": "Unhealthy"})
    assert "peak AQI 172" in text and "N95" in text
