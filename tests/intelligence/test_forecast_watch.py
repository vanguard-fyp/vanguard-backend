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
RIVER_LINE = {"river": {"river_rp2_m3s": 30.0, "river_fit": [25.0, 5.0], "river_median_by_month": {}}}


def test_flood_from_heavy_rain_and_from_the_river_flood_flow_inside_the_window_only():
    hit = fw.evaluate("flood", cond(rain=[3.0] * 24 + [0.0] * 48), window_hours=72)  # 72 mm in 24 h
    assert hit and hit["score"] >= 55 and hit["signals"]["rainfall_24h_mm"] == 72.0 and hit["projected_within_hours"] == 20
    assert fw.evaluate("flood", cond(rain=[0.5] * 72), window_hours=72) is None  # 36 mm: below the line
    rising = river([20.0] * 30 + [20.0, 25.0, 40.0, 40.0, 30.0, 25.0, 20.0])  # passes 30 m3/s on day 2
    # Without the river's own flood flow a rise is not judged ("2x today" fired on every small stream).
    assert fw.evaluate("flood", cond(), rising, window_hours=72) is None
    hit = fw.evaluate("flood", cond(), rising, window_hours=72, clim=RIVER_LINE)
    assert hit and hit["signals"]["river_peak_m3s"] == 40.0 and hit["projected_within_hours"] == 48
    late = river([20.0] * 30 + [20.0, 20.0, 20.0, 20.0, 20.0, 45.0, 45.0])  # rise only on day 5
    assert fw.evaluate("flood", cond(), late, window_hours=72, clim=RIVER_LINE) is None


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
    data = {"areas": areas, "conditions": [[wet], [wet], [cond()]], "river": [None, None, None], "fires": None, "fetched_at": "x"}
    with patch.object(fw, "fetch_watch_data", return_value=data):
        cands, available = fw.compute_forecast_candidates()
    assert available == {"forecast": True, "river": True, "fires": False}
    flood = [c for c in cands if c["prediction_key"] == "flood:Kelantan"]
    assert len(flood) == 1 and flood[0]["hazard_type"] == "Flood"
    assert flood[0]["exposed_population"] == 700_000
    assert sorted(flood[0]["signals"]["districts_affected"]) == ["Kota Bharu", "Pasir Mas"]
    assert not any(c["state"] == "Johor" for c in cands)


def test_rain_hazards_use_the_wettest_point_and_others_the_centre():
    area = {"id": "a1", "state": "Pahang", "district": "Jerantut", "population": 90_000, "centroid_lat": 4.26, "centroid_lng": 102.55}
    dry, wet = cond(), cond(rain=[3.5] * 24 + [0.0] * 48, gust=[90.0] * 72)
    data = {"areas": [area], "rain_points": [[(4.26, 102.55), (3.91, 102.11)]], "conditions": [[dry, wet]],
            "river": [None], "river_from": ["centre"], "fires": None, "fetched_at": "x"}
    with patch.object(fw, "fetch_watch_data", return_value=data):
        cands, _ = fw.compute_forecast_candidates()
    flood = next(c for c in cands if c["hazard_type"] == "Flood")
    assert flood["signals"]["rain_points_checked"] == 2 and flood["signals"]["rain_point"] == "3.910, 102.110"
    assert not any(c["hazard_type"] == "Severe Storm" for c in cands)  # gusts at a non-centre point do not count


def test_main_river_line_is_not_applied_to_a_centre_reading(monkeypatch):
    area = {"id": "a1", "state": "Pahang", "district": "Temerloh", "centroid_lat": 3.59, "centroid_lng": 102.26}
    clim = {**RIVER_LINE, "river_point": [3.78, 102.32]}
    monkeypatch.setattr(fw.climatology, "get", lambda area_id: clim)
    rising = river([20.0] * 30 + [20.0, 25.0, 40.0, 40.0, 30.0, 25.0, 20.0])
    base = {"areas": [area], "rain_points": [[(3.59, 102.26)]], "conditions": [[cond()]], "river": [rising],
            "fires": None, "fetched_at": "x"}
    with patch.object(fw, "fetch_watch_data", return_value={**base, "river_from": ["centre"]}):
        assert not [c for c in fw.compute_forecast_candidates()[0] if c["hazard_type"] == "Flood"]
    with patch.object(fw, "fetch_watch_data", return_value={**base, "river_from": ["main"]}):
        flood = next(c for c in fw.compute_forecast_candidates()[0] if c["hazard_type"] == "Flood")
    assert flood["signals"]["river_point"] == "district's main river"


def test_flood_prediction_carries_the_backtest_figure(monkeypatch):
    monkeypatch.setattr(fw, "_backtest", {"region": "Pahang", "period": "2023-01 to 2026-06", "source": "NADMA",
                                          "note": "n", "bands": [{"label": "just over the line", "min": 1.0, "max": 1.25,
                                                                  "alarms": 56, "followed_by_flood": 12}]})
    figure = fw._backtest_figure(1.1)
    assert figure and figure["alarms"] == 56 and figure["followed_by_flood"] == 12 and figure["region"] == "Pahang"
    assert fw._backtest_figure(3.0) is None  # no band: no figure rather than a guess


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


# --------------------------------------------------------------------------- landslide slope (T7)
def test_landslide_needs_a_slope_not_just_height():
    soaked = dict(rain=[1.2] * 72, past7=120.0)
    steep_low = fw.evaluate("landslide", cond(**soaked, elev=60.0), window_hours=72, slope_deg=24.0)
    assert steep_low and steep_low["signals"]["slope_deg"] == 24.0  # steep hill near sea level
    assert fw.evaluate("landslide", cond(**soaked, elev=900.0), window_hours=72, slope_deg=4.0) is None  # flat plateau
    unknown = fw.evaluate("landslide", cond(**soaked, elev=600.0), window_hours=72)
    assert unknown and unknown["signals"]["slope_basis"].startswith("height only")  # old test, and it says so


def test_slope_is_the_steepest_direction_and_cached(monkeypatch):
    from app.services.intelligence import terrain

    assert terrain.slope_from([100.0, 100.0, 100.0 + terrain.STEP_M, 100.0, 90.0]) == 45.0
    calls = []

    def fake(coords):
        calls.append(len(coords))
        return [100.0, 190.0, 100.0, 100.0, 100.0] * (len(coords) // 5)

    monkeypatch.setattr(terrain, "_fetch_elevations", fake)
    first = terrain.slopes([(4.47, 101.48), (4.60, 101.38)])
    assert first == [19.8, 19.8] and calls == [10]
    assert terrain.slopes([(4.47, 101.48)]) == [19.8] and calls == [10]  # cached: no second request


def test_state_warning_lists_each_district_with_its_own_score():
    areas = [
        {"id": "a1", "state": "Kelantan", "district": "Kota Bharu", "population": 500_000, "centroid_lat": 6.1, "centroid_lng": 102.2},
        {"id": "a2", "state": "Kelantan", "district": "Pasir Mas", "population": 200_000, "centroid_lat": 6.0, "centroid_lng": 102.1},
        {"id": "a3", "state": "Kelantan", "district": "Tumpat", "centroid_lat": 6.2, "centroid_lng": 102.1},
    ]
    heavy, moderate = cond(rain=[5.0] * 24 + [0.0] * 48), cond(rain=[3.0] * 24 + [0.0] * 48)
    data = {"areas": areas, "conditions": [[moderate], [heavy], [cond()]], "river": [None] * 3, "fires": None, "fetched_at": "x"}
    with patch.object(fw, "fetch_watch_data", return_value=data):
        flood = next(c for c in fw.compute_forecast_candidates()[0] if c["prediction_key"] == "flood:Kelantan")
    rows = flood["signals"]["district_scores"]
    assert [r["district"] for r in rows] == ["Pasir Mas", "Kota Bharu"]  # worst first; Tumpat stayed dry
    assert rows[0]["score"] > rows[1]["score"] and rows[0]["population"] == 200_000
    single = {"areas": areas[:1], "conditions": [[heavy]], "river": [None], "fires": None, "fetched_at": "x"}
    with patch.object(fw, "fetch_watch_data", return_value=single):
        one = next(c for c in fw.compute_forecast_candidates()[0] if c["hazard_type"] == "Flood")
    assert "district_scores" not in one["signals"]  # one district: nothing extra to list
