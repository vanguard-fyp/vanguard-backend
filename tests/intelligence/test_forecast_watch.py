"""Forecast watch (every hazard predicted from forecasts) and GDACS / scan fixes."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from unittest.mock import patch

from agent.tools.weather.hazard_data import HourlyConditions, RiverDischarge
from app.services.intelligence import forecast_watch as fw
from app.services.intelligence import prediction_service as ps
from tests.conftest import AREA_POLYGON


def cond(rain=None, gust=None, rh=80.0, temp=28.0, past7=10.0, past30=200.0, elev=50.0) -> HourlyConditions:
    rain = rain or [0.0] * 72
    return HourlyConditions(
        times=[f"t{h}" for h in range(72)], wind_kmh=[10.0] * 72, gust_kmh=gust or [20.0] * 72,
        humidity_pct=[rh] * 72, temperature_c=[temp] * 72, precip_mm=rain, past_7d_rain_mm=past7,
        past_30d_rain_mm=past30, elevation_m=elev, retrieved_at="x",
    )


def river(values, today=30) -> RiverDischarge:
    return RiverDischarge(dates=[f"d{i}" for i in range(len(values))], discharge_m3s=values, today_index=today, retrieved_at="x")


# --------------------------------------------------------------------------- per hazard
def test_flood_from_heavy_rain_and_from_rising_river_inside_the_window_only():
    hit = fw.evaluate("flood", cond(rain=[3.0] * 24 + [0.0] * 48), window_hours=72)  # 72 mm in 24 h
    assert hit and hit["score"] >= 55 and hit["signals"]["rainfall_24h_mm"] == 72.0 and hit["projected_within_hours"] == 20
    assert fw.evaluate("flood", cond(rain=[0.5] * 72), window_hours=72) is None  # 36 mm: below the line
    rising = river([20.0] * 30 + [20.0, 25.0, 40.0, 40.0, 30.0, 25.0, 20.0])  # 2× today on day 2
    hit = fw.evaluate("flood", cond(), rising, window_hours=72)
    assert hit and hit["signals"]["river_peak_vs_today"] == 2.0 and hit["projected_within_hours"] == 48
    late = river([20.0] * 30 + [20.0, 20.0, 20.0, 20.0, 20.0, 45.0, 45.0])  # rise only on day 5
    assert fw.evaluate("flood", cond(), late, window_hours=72) is None


def test_flash_flood_landslide_storm():
    assert fw.evaluate("flash_flood", cond(rain=[0.0] * 5 + [35.0] + [0.0] * 66), window_hours=72)["projected_within_hours"] == 5
    soaked_hill = cond(rain=[1.2] * 72, past7=120.0, elev=600.0)  # 86 mm on soaked hills
    assert fw.evaluate("landslide", soaked_hill, window_hours=72)
    assert fw.evaluate("landslide", cond(rain=[1.2] * 72, past7=120.0, elev=20.0), window_hours=72) is None  # flat coast
    storm = fw.evaluate("storm", cond(gust=[30.0] * 10 + [75.0] * 5 + [30.0] * 57), window_hours=72)
    assert storm["signals"]["max_gust_kmh"] == 75.0 and storm["projected_within_hours"] == 10


def test_drought_needs_a_dry_month_and_low_flow_agrees():
    assert fw.evaluate("drought", cond(past30=218.0), river([20.0] * 30 + [10.0] * 7), window_hours=72) is None  # wet month
    dry = fw.evaluate("drought", cond(past30=25.0), river([20.0] * 30 + [10.0] * 7), window_hours=72)
    assert dry and dry["agreeing"] == 2 and dry["score"] >= 65
    assert fw.evaluate("drought", cond(rain=[1.0] * 72, past30=25.0), window_hours=72) is None  # rain is coming


def test_fire_from_satellite_and_fire_weather():
    assert fw.evaluate("fire", cond(), fire_count_24h=4, window_hours=72)["projected_within_hours"] == 0
    hot = fw.evaluate("fire", cond(rh=40.0, temp=33.0), fire_count_24h=None, window_hours=72)
    assert hot and hot["signals"]["hot_dry_hours"] == 72
    assert fw.evaluate("fire", cond(), fire_count_24h=0, window_hours=72) is None


def test_gas_flares_and_fires_across_the_border_are_not_counted():
    area = {"id": "A", "state": "Kelantan", "district": "Kota Bharu", "centroid_lat": 6.13, "centroid_lng": 102.25,
            "geometry": AREA_POLYGON, "bbox": [102.20, 6.08, 102.30, 6.18]}
    now = datetime.now(UTC)

    def det(lat, lng, days_ago):
        t = now - timedelta(days=days_ago, hours=1)
        return {"lat": lat, "lng": lng, "date": t.strftime("%Y-%m-%d"), "time": t.strftime("%H%M")}

    flare = [det(6.10, 102.22, d) for d in range(4)]  # same spot 4 days running
    fresh = [det(6.15, 102.27, 0)]  # new fire inside the district
    outside = [det(6.40, 102.60, 0)]  # outside the boundary
    counts = fw._fires_by_area(flare + fresh + outside, [area])
    assert counts == {"A": 1}
    assert fw._fires_by_area(None, [area]) is None  # unavailable ≠ "no fires"


def test_candidates_one_per_hazard_and_state_with_incident_type_names():
    areas = [
        {"id": "a1", "state": "Kelantan", "district": "Kota Bharu", "population": 500_000, "centroid_lat": 6.1, "centroid_lng": 102.2},
        {"id": "a2", "state": "Kelantan", "district": "Pasir Mas", "population": 200_000, "centroid_lat": 6.0, "centroid_lng": 102.1},
        {"id": "a3", "state": "Johor", "district": "Muar", "population": 300_000, "centroid_lat": 2.0, "centroid_lng": 102.6},
    ]
    wet = cond(rain=[3.5] * 24 + [0.0] * 48)
    data = {"areas": areas, "conditions": [wet, wet, cond()], "river": [None, None, None], "fires": None, "fetched_at": "x"}
    with patch.object(fw, "fetch_watch_data", return_value=data):
        cands, available = fw.compute_forecast_candidates()
    assert available == {"forecast": True, "river": True, "fires": False}
    flood = [c for c in cands if c["prediction_key"] == "flood:Kelantan"]
    assert len(flood) == 1 and flood[0]["hazard_type"] == "Flood"
    assert flood[0]["exposed_population"] == 700_000
    assert sorted(flood[0]["signals"]["districts_affected"]) == ["Kota Bharu", "Pasir Mas"]
    assert not any(c["state"] == "Johor" for c in cands)


# --------------------------------------------------------------------------- GDACS fixes
def test_gdacs_dates_and_missing_coordinates():
    from agent.nodes.incident.predict_emerging import _hours_since
    from app.services.gdacs.gdacs_service import _parse_xml_feed

    assert 0 < _hours_since((datetime.now(UTC) - timedelta(hours=5)).strftime("%a, %d %b %Y %H:%M:%S GMT")) < 6
    xml = """<rss xmlns:gdacs="http://www.gdacs.org" xmlns:georss="http://www.georss.org/georss"><channel>
      <item><title>FL</title><gdacs:eventtype>FL</gdacs:eventtype><gdacs:eventid>1</gdacs:eventid></item>
      <item><title>TC</title><gdacs:eventtype>TC</gdacs:eventtype><gdacs:eventid>2</gdacs:eventid>
        <georss:point>5.5 104.0</georss:point></item></channel></rss>"""
    events = _parse_xml_feed(xml)
    assert [e["eventId"] for e in events] == ["2"]  # no 0,0 event


def test_a_source_that_was_down_keeps_its_predictions(fake_db):
    fake_db.tables["hazard_predictions"] = [
        {"id": "p1", "prediction_key": "flood:Kelantan", "is_current": True, "status": "active", "version": 1},
        {"id": "p2", "prediction_key": "gdacs:FL-9:0302", "is_current": True, "status": "active", "version": 1},
    ]
    sources = {"forecast": True, "river": True, "fire_satellite": False, "air_quality": True, "gdacs": False}
    with patch.object(ps, "compute_all_candidates", return_value=([], sources)):
        out = ps.run_scan(with_advisory=False)
    status = {r["prediction_key"]: r["status"] for r in fake_db.tables["hazard_predictions"]}
    assert out["expired"] == 1 and status == {"flood:Kelantan": "expired", "gdacs:FL-9:0302": "active"}
    assert ps.scan_status()["sources"]["gdacs"] is False
