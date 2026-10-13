"""Haze early warning from the CAMS PM2.5 forecast."""

from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from agent.tools.weather.air_quality import aqi_category, pm25_to_aqi
from app.services.intelligence import prediction_service as ps

MYT = timezone(timedelta(hours=8))
NOW = datetime(2026, 10, 11, 6, 30, tzinfo=MYT)
# one past day + three forecast days, as requested from the API
TIMES = [(datetime(2026, 10, 10, tzinfo=MYT) + timedelta(hours=h)).strftime("%Y-%m-%dT%H:00") for h in range(96)]


def test_pm25_to_aqi_uses_epa_breakpoints():
    assert pm25_to_aqi(9.0) == 50
    assert pm25_to_aqi(35.5) == 101
    assert pm25_to_aqi(55.4) == 150
    assert aqi_category(160) == "Unhealthy"


def test_haze_signal_finds_first_unhealthy_24h_mean():
    # clean air until 18:00 today, then 80 µg/m³ smoke
    pm = [10.0 if h < 24 + 18 else 80.0 for h in range(96)]
    sig = ps.haze_signal(TIMES, pm, NOW)
    assert sig["peak_pm25_24h"] == 80.0 and sig["peak_aqi"] == pm25_to_aqi(80)
    # trailing mean crosses 35.5 once 9 smoky hours are in the window: 18:00 + 8 → 02:00 = 20 h after 06:00
    assert sig["hours_until_exceed"] == 20
    assert ps.haze_signal(TIMES, [10.0] * 96, NOW)["hours_until_exceed"] is None


def test_haze_candidates_one_per_state_and_none_when_clean():
    areas = (
        {"id": "a1", "state": "Selangor", "district": "Klang", "population": 1000, "centroid_lat": 3.0, "centroid_lng": 101.4},
        {"id": "a2", "state": "Selangor", "district": "Sepang", "population": 500, "centroid_lat": 2.8, "centroid_lng": 101.7},
        {"id": "a3", "state": "Sabah", "district": "Ranau", "population": 90, "centroid_lat": 5.9, "centroid_lng": 116.6},
    )
    smoky = {"times": TIMES, "pm2_5": [70.0] * 96}
    worse = {"times": TIMES, "pm2_5": [120.0] * 96}
    clean = {"times": TIMES, "pm2_5": [8.0] * 96}
    with patch("app.services.geo.administrative_area_service._cached_areas", return_value=areas), \
         patch("agent.tools.weather.air_quality.get_pm25_forecasts", return_value=[smoky, worse, clean]):
        cands = ps.compute_haze_candidates(NOW)
    assert len(cands) == 1
    c = cands[0]
    assert c["prediction_key"] == "haze:Selangor" and c["hazard_type"] == "Haze"
    assert c["district"] == "Sepang"  # worst district leads
    assert c["exposed_population"] == 1500
    assert c["projected_within_hours"] == 0.0
    assert c["signals"]["districts_affected"] == ["Sepang", "Klang"]
    assert 55 <= c["hazard_score"] <= 100

    with patch("app.services.geo.administrative_area_service._cached_areas", return_value=areas), \
         patch("agent.tools.weather.air_quality.get_pm25_forecasts", return_value=None):
        assert ps._haze_scan(NOW) == ([], False)  # unavailable is not "clean air"
