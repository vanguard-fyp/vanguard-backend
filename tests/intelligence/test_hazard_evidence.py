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
    assert hz.hazard_family("Flash Flood") == "flash_flood"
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


# --------------------------------------------------------------------------- drought / fire
def test_drought_trend_follows_falling_river_flow():
    river = RiverDischarge(
        dates=[f"d{i}" for i in range(37)],
        discharge_m3s=[20.0] * 30 + [10.0, 8.0, 6.0, 5.0, 5.0, 5.0, 5.0],
        today_index=30, retrieved_at="x",
    )
    inputs = hz.HazardInputs(family="drought", river=river, requested=("conditions", "river"))
    steps, driver, _ = hz.trajectory("drought", inputs)
    by_h = {s.hour_offset: s for s in steps}
    assert "river flow" in driver and by_h[0].growth == 1.0
    assert by_h[24].growth == 1.25 and "80% of today" in by_h[24].note
    assert by_h[72].growth == 2.0  # flow halved → doubled
    obs = hz.observations("drought", inputs)
    assert obs["river_discharge"]["today_vs_recent_median"] == 0.5
    assert [c.code for c in hz.access_constraints("drought", obs)] == ["LOW_RIVER_FLOW"]
    assert hz.weather_condition_text("drought", obs).startswith("Dry spell")


def test_fire_uses_satellite_detections():
    from datetime import UTC, datetime, timedelta

    from agent.tools.weather.hazard_data import FireHotspots

    now = datetime.now(UTC)
    det_ = lambda h, km: {"date": (now - timedelta(hours=h)).strftime("%Y-%m-%d"),  # noqa: E731
                          "time": (now - timedelta(hours=h)).strftime("%H%M"), "km": km, "frp_mw": 12.0}
    hs = FireHotspots(detections=[det_(2, 3.1), det_(5, 4.0), det_(30, 9.0)], days=2, radius_km=15, retrieved_at="x")
    inputs = hz.HazardInputs(family="fire", hotspots=hs, requested=("conditions", "pm25", "hotspots"))
    obs = hz.observations("fire", inputs)
    fd = obs["satellite_fire_detections"]
    assert fd["detections_last_24h"] == 2 and fd["detections_previous_24h"] == 1 and fd["nearest_km"] == 3.1
    assert "ACTIVE_FIRE_NEARBY" in [c.code for c in hz.access_constraints("fire", obs)]
    factor, label, signals = hz.corroboration_factor("fire", inputs)
    assert signals["fire_detections_24h"] == 2 and factor == 0.2 and "satellite" in label
    # No key / service down → reported as unavailable, never as "no fire".
    empty = hz.HazardInputs(family="fire", requested=("conditions", "pm25", "hotspots"))
    assert hz.observations("fire", empty)["satellite_fire_detections"] is None
    items = {e.key: e.status for e in hz.evidence_items("fire", empty, hz.observations("fire", empty), "t")}
    assert items["fire_detections"] == "unavailable"


def test_drought_gets_an_impact_radius_and_plain_assumptions():
    assert det.impact_radius_km("Drought", "Medium") == 10.5  # family fallback 15 km × 0.7
    _, basis = det.required_personnel("Medium", 0, 11229)
    assert basis == "Suggested responders: 20 (8 for Medium severity + 12 for about 11,229 people exposed)."
    assert "doubles if flow halves" in hz.trend_explanation("drought")


# --------------------------------------------------------------------------- all nine incident types
INCIDENT_TYPES = ["Flood", "Landslide", "Flash Flood", "Forest Fire", "Severe Storm", "Haze", "Earthquake", "Drought", "Other"]
EXPECTED_EVIDENCE = {
    "Flood": {"weather_forecast", "river_discharge"},
    "Flash Flood": {"weather_forecast", "surface_conditions"},
    "Landslide": {"weather_forecast", "surface_conditions"},
    "Severe Storm": {"weather_forecast", "surface_conditions"},
    "Haze": {"air_quality", "surface_conditions"},
    "Forest Fire": {"surface_conditions", "air_quality", "fire_detections"},
    "Drought": {"surface_conditions", "river_discharge"},
    "Earthquake": {"recent_earthquakes"},
    "Other": set(),
}
NO_TREND = {"Earthquake", "Other"}


def _all_feeds(externals):
    from datetime import UTC, datetime, timedelta

    from agent.tools.disaster.earthquakes import RecentQuakes

    river = RiverDischarge(dates=[f"d{i}" for i in range(37)], discharge_m3s=[50.0] * 30 + [40.0, 35.0, 30.0, 30.0, 30.0, 30.0, 30.0],
                           today_index=30, retrieved_at="x")
    externals["conditions"] = _conditions([30.0] * 72, rh=45.0, temp=33.0)
    externals["river"] = river
    externals["pm25"] = _pm25([80.0] * 96)
    t = (datetime.now(UTC) - timedelta(hours=3)).isoformat()
    externals["quakes"] = RecentQuakes(events=[{"mag": 4.6, "km": 30.0, "time": t, "place": "x"}], radius_km=150,
                                       days=7, min_magnitude=2.5, retrieved_at="x")


def test_every_incident_type_gets_its_own_evidence_and_a_clear_trend(fake_db, externals, monkeypatch):
    import re

    monkeypatch.setattr(hz, "_now_key", lambda: NOW)
    _all_feeds(externals)
    inc = fake_db.tables["incidents"][0]
    inc["affected_population"] = 4000
    inc["field_verification"] = {}
    for name in INCIDENT_TYPES:
        fake_db.tables["disaster_types"] = [{"id": FLOOD_TYPE_ID, "name": name}]
        fake_db.tables["incident_assessments"] = []
        hz.clear_fetch_cache()
        model, _ = pipeline.request_assessment(INCIDENT_ID, trigger="manual_reassess")
        result = pipeline.run_assessment(model.id)
        assert result.status in ("completed", "partial"), (name, result.status, result.error)
        assert result.stage_status["weather"] == "ok", (name, result.stage_status)
        keys = {e["key"] for e in result.evidence}
        assert EXPECTED_EVIDENCE[name] <= keys, (name, keys)
        f = result.forecast
        if name in NO_TREND:
            assert f["status"] == "unavailable" and f["note"], name
        else:
            assert f["status"] == "ok" and len(f["points"]) >= 2, (name, f.get("note"))
            assert all(p.get("driver_note") for p in f["points"]), name
        # Assumptions are plain language (no internal model ids) and name the hazard.
        text = " ".join(result.assumptions)
        assert not re.search(r"exposure-v\d|staffing-v\d|hazard_evidence module", text), (name, text)
        assert result.model_metadata["hazard_family"] == hz.hazard_family(name)


def test_flash_flood_reacts_to_a_single_burst():
    from agent.tools.weather.get_forecast import HourlyPrecipitation

    precip = HourlyPrecipitation(times=[f"t{h}" for h in range(72)], precip_mm=[0.0, 0.0, 45.0] + [0.0] * 69,
                                 timezone="x", retrieved_at="x", source_url="x", latitude=0, longitude=0)
    by_h = {s.hour_offset: s for s in hz.trajectory("flash_flood", hz.HazardInputs(family="flash_flood", precip=precip))[0]}
    flood_h = {s.hour_offset: s for s in hz.trajectory("flood", hz.HazardInputs(family="flood", precip=precip))[0]}
    assert by_h[3].growth == 2.0 and "heaviest hour 45 mm" in by_h[3].note  # 45 mm in one hour
    assert flood_h[3].growth == 1.75  # same rain, river-scale flood rule: 45 / 60


def test_landslide_counts_wet_ground():
    from agent.tools.weather.get_forecast import HourlyPrecipitation

    precip = HourlyPrecipitation(times=[f"t{h}" for h in range(72)], precip_mm=[1.0] * 72,
                                 timezone="x", retrieved_at="x", source_url="x", latitude=0, longitude=0)
    dry = _conditions([10.0] * 72)
    dry.past_7d_rain_mm = 0.0
    soaked = _conditions([10.0] * 72)
    soaked.past_7d_rain_mm = 150.0
    g = lambda c: {s.hour_offset: s.growth for s in hz.trajectory("landslide", hz.HazardInputs(family="landslide", precip=precip, conditions=c))[0]}  # noqa: E731
    assert g(dry)[24] == 1.4 and g(soaked)[24] == 1.8  # 24 mm / 60, ×2 on soaked ground


def test_earthquake_aftershocks_are_reported():
    from datetime import UTC, datetime, timedelta

    from agent.tools.disaster.earthquakes import RecentQuakes

    t = (datetime.now(UTC) - timedelta(hours=2)).isoformat()
    q = RecentQuakes(events=[{"mag": 5.1, "km": 12.0, "time": t, "place": "Ranau"}], radius_km=150, days=7,
                     min_magnitude=2.5, retrieved_at="x")
    obs = hz.observations("earthquake", hz.HazardInputs(family="earthquake", quakes=q, requested=("quakes",)))
    assert obs["recent_earthquakes"]["count_last_24h"] == 1 and obs["recent_earthquakes"]["largest_magnitude"] == 5.1
    assert [c.code for c in hz.access_constraints("earthquake", obs)] == ["AFTERSHOCKS"]


def test_fetches_are_cached_briefly(monkeypatch):
    calls = []
    hz.clear_fetch_cache()
    fn = lambda: calls.append(1) or {"ok": True}  # noqa: E731
    assert hz._cached_fetch("x", 3.1, 101.6, fn) == {"ok": True}
    assert hz._cached_fetch("x", 3.101, 101.601, fn) == {"ok": True}  # same ~1 km cell
    assert len(calls) == 1
    none_calls = []
    hz._cached_fetch("y", 3.1, 101.6, lambda: none_calls.append(1))
    hz._cached_fetch("y", 3.1, 101.6, lambda: none_calls.append(1))
    assert len(none_calls) == 2  # failures are not cached
    hz.clear_fetch_cache()
