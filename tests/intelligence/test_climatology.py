"""Local climate history: statistics, storage, and flood/drought lines per district."""

from __future__ import annotations

import json
from datetime import date, timedelta

from app.services.intelligence import climatology as cl
from app.services.intelligence import forecast_watch as fw
from tests.intelligence.test_forecast_watch import cond, river

# The real function (conftest swaps in an offline stub for every test).
_REAL_FIND_MAIN_RIVER = cl.find_main_river


def _days(years: int, rain_for):
    start = date(1995, 1, 1)
    times, rain = [], []
    for i in range(365 * years):
        d = start + timedelta(days=i)
        times.append(d.isoformat())
        rain.append(rain_for(d))
    return times, rain


def test_return_levels_and_periods_are_consistent():
    maxima = [80.0, 95.0, 110.0, 70.0, 130.0, 90.0, 100.0, 85.0, 120.0, 75.0, 105.0, 115.0]
    fit = cl.gumbel(maxima)
    assert fit is not None
    rp2, rp10 = cl.return_level(fit, 2), cl.return_level(fit, 10)
    assert 85 < rp2 < 105 and rp10 > rp2  # 2-year event near the median annual maximum
    assert abs(cl.return_period(fit, rp10) - 10) < 0.2
    assert cl.gumbel([50.0] * 5) is None  # too few years to fit


def test_rain_summary_from_daily_history():
    # One 100-140 mm storm a year on otherwise 5 mm days.
    times, rain = _days(20, lambda d: 100.0 + (d.year % 5) * 10 if d.timetuple().tm_yday == 330 else 5.0)
    summary = cl.summarise_rain(times, rain)
    assert summary is not None
    assert 100 <= summary["rain_1d_rp2"] <= 125 and summary["rain_1d_rp10"] > summary["rain_1d_rp2"]
    assert summary["rain_3d_rp2"] > summary["rain_1d_rp2"]  # 3 days include the storm plus wet days
    assert summary["rain_30d_dry_p10_by_month"]["6"] == 150.0  # 30 × 5 mm in a storm-free month


def test_summaries_are_kept_in_memory_and_a_small_file(monkeypatch):
    summary = {"rain": {"rain_1d_rp2": 120.0}, "river": None, "fetched_at": 9e12, "sources": {}}
    monkeypatch.setattr(cl, "fetch_summary", lambda lat, lng, river_point=None: summary)
    areas = [{"id": "a1", "centroid_lat": 6.1, "centroid_lng": 102.2}, {"id": "a2", "centroid_lat": 3.1, "centroid_lng": 101.6}]
    assert cl.ensure(areas, budget=1) == 1  # the per-scan budget limits downloads
    assert cl.get("a1")["rain"]["rain_1d_rp2"] == 120.0 and cl.get("a2") is None
    saved = json.loads(cl.CACHE_FILE.read_text(encoding="utf-8"))
    assert saved["version"] == cl.VERSION and set(saved["districts"]) == {"a1"}
    assert cl.CACHE_FILE.stat().st_size < 1024  # summaries only, never the raw history
    assert cl.ensure(areas[:1]) == 0  # fresh entries are not fetched again


def _clim(rp2_1d=150.0, rp2_3d=250.0, river_rp2=None, dry_p10=None):
    rain = {"rain_1d_rp2": rp2_1d, "rain_3d_rp2": rp2_3d, "rain_1d_fit": [rp2_1d - 10, 25.0],
            "rain_3d_fit": [rp2_3d - 15, 40.0], "rain_30d_dry_p10_by_month": dry_p10 or {}}
    riv = {"river_rp2_m3s": river_rp2, "river_fit": [river_rp2 * 0.9, river_rp2 * 0.2],
           "river_median_by_month": {}} if river_rp2 else None
    return {"rain": rain, "river": riv}


def test_flood_line_follows_the_districts_own_climate():
    wet_day = cond(rain=[4.0] * 24 + [0.0] * 48)  # 96 mm in 24 h
    # Above the fixed national line (60 mm), but ordinary where 150 mm days come every 2 years.
    assert fw.evaluate("flood", wet_day, window_hours=72)["signals"]["threshold_basis"] == fw.FIXED_BASIS
    assert fw.evaluate("flood", wet_day, window_hours=72, clim=_clim()) is None
    # The same rain where the 2-year day is only 80 mm is an unusual event there.
    hit = fw.evaluate("flood", wet_day, window_hours=72, clim=_clim(rp2_1d=80.0, rp2_3d=130.0))
    assert hit and hit["signals"]["threshold_basis"] == fw.LOCAL_BASIS
    assert hit["signals"]["rain_24h_1in2y_mm"] == 80.0 and hit["signals"]["rain_24h_return_period_years"] > 2


def test_flood_river_uses_its_2_year_flood_flow():
    rising = river([40.0] * 30 + [40.0, 60.0, 130.0] + [40.0] * 4)
    hit = fw.evaluate("flood", cond(), rising, window_hours=72, clim=_clim(river_rp2=100.0))
    assert hit and hit["signals"]["river_peak_m3s"] == 130.0 and hit["signals"]["river_1in2y_m3s"] == 100.0
    assert hit["projected_within_hours"] == 48
    # Tripling today's flow is not a flood if it stays below the river's 2-year flood flow.
    assert fw.evaluate("flood", cond(), rising, window_hours=72, clim=_clim(river_rp2=200.0)) is None


def test_drought_uses_the_months_driest_decile(monkeypatch):
    month = str(fw.get_myr_now().month)
    dry = cond(past30=90.0)
    assert fw.evaluate("drought", dry, window_hours=72) is None  # 90 mm is above the fixed 60 mm line
    hit = fw.evaluate("drought", dry, window_hours=72, clim=_clim(dry_p10={month: 120.0}))
    assert hit and hit["signals"]["rain_30d_dry_p10_mm"] == 120.0


def test_assessment_uses_the_districts_heavy_rain_line(fake_db, externals, monkeypatch):
    from app.services.intelligence import pipeline
    from tests.conftest import INCIDENT_ID

    summary = {"rain": {"rain_1d_rp2": 95.0, "rain_3d_rp2": 180.0, "rain_1d_fit": [85.0, 20.0],
                        "rain_3d_fit": [165.0, 30.0], "rain_30d_dry_p10_by_month": {}},
               "river": None, "fetched_at": 9e12, "sources": {}}
    monkeypatch.setattr(cl, "fetch_summary", lambda lat, lng, river_point=None: summary)
    model, _ = pipeline.request_assessment(INCIDENT_ID, trigger="manual_reassess")
    result = pipeline.run_assessment(model.id)
    assert result is not None
    assert any("Heavy rain here means 95 mm in 24 h" in a and "Kota Bharu" in a for a in result.assumptions)


def test_assessment_falls_back_to_the_national_line(fake_db, externals):
    from app.services.intelligence import pipeline
    from tests.conftest import INCIDENT_ID

    model, _ = pipeline.request_assessment(INCIDENT_ID, trigger="manual_reassess")
    result = pipeline.run_assessment(model.id)
    assert any("national line (60 mm in 24 h)" in a for a in result.assumptions)


def test_main_river_is_the_sampled_cell_with_the_most_flow(monkeypatch):
    from types import SimpleNamespace

    import app.services.geo.administrative_area_service as aas
    from tests.conftest import AREA_POLYGON

    area = {"id": "A", "district": "Kota Bharu", "centroid_lat": 6.13, "centroid_lng": 102.25,
            "geometry": AREA_POLYGON, "bbox": [102.20, 6.08, 102.30, 6.18]}
    points = aas.sample_points(area, cl.RIVER_CANDIDATES)
    flows = [[3.0] * 10 for _ in points]
    flows[2] = [900.0] * 10  # the main river
    body = [{"daily": {"river_discharge": f}} for f in flows]
    calls = []

    def fake_get(url, params=None, timeout=None):
        calls.append(params)
        return SimpleNamespace(raise_for_status=lambda: None, json=lambda: body)

    monkeypatch.setattr(cl, "find_main_river", _REAL_FIND_MAIN_RIVER)
    monkeypatch.setattr(cl.httpx, "get", fake_get)
    assert cl.find_main_river(area) == points[2]
    assert len(calls) == 1 and calls[0]["start_date"] == f"{cl.RIVER_PICK_YEAR}-01-01"  # one light request

    def failing(*_a, **_k):
        raise RuntimeError("429")

    monkeypatch.setattr(cl.httpx, "get", failing)
    assert cl.find_main_river(area) is None  # falls back to the centre, never guesses
    assert cl.find_main_river({**area, "geometry": None}) is None


def test_river_point_is_kept_with_the_summary(monkeypatch):
    stored = {"rain": None, "river": {"river_rp2_m3s": 2400.0}, "river_point": [3.78, 102.32], "fetched_at": 9e12}
    monkeypatch.setitem(cl._store, "A", stored)
    monkeypatch.setattr(cl, "_loaded", True)
    assert cl.river_point("A") == (3.78, 102.32)
    assert cl.river_point("missing") is None
