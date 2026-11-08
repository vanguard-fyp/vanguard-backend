"""Observed flood conditions from JPS gauges: parsing, data hygiene, rules."""

from __future__ import annotations

from datetime import datetime, timedelta

from app.services.intelligence import jps_watch as jw

NOW = datetime(2026, 10, 22, 19, 10, tzinfo=jw.MYT)
KL = {"id": "kl", "state": "W.p. Kuala Lumpur", "district": "Kuala Lumpur", "centroid_lat": 3.14, "centroid_lng": 101.69}
GOMBAK = {"id": "gb", "state": "Selangor", "district": "Gombak", "centroid_lat": 3.3, "centroid_lng": 101.6}
PETALING = {"id": "pt", "state": "Selangor", "district": "Petaling", "centroid_lat": 3.1, "centroid_lng": 101.6}
AREAS = [KL, GOMBAK, PETALING]


def _wl_row(n, name, district, when, level, normal, alert, warning, danger):
    # As published: rows are not closed, cells follow the "No" cell.
    return (f"<td data-th='No'>{n}<td data-th='Station ID'>ID{n}<td>{name}<td>{district}<td>Sungai Klang<td>Sg. X"
            f"<td>{when}<td><a href='#'>{level}</a><td>{normal}<td>{alert}<td>{warning}<td>{danger}")


def _rf_row(n, name, district, when, today, last_hour):
    days = "".join("<td>1.0" for _ in range(6))
    return f"<td data-th='No'>{n}<td data-th='Station ID'>R{n}<td>{name}<td>{district}<td>{when}{days}<td>{today}<td class='info'>{last_hour}"


def _page(rows):
    return "<table><thead><tr><th>No.</th></tr></thead><tbody>" + "".join(rows) + "</tbody></table>"


def test_water_levels_classified_and_bad_readings_dropped():
    page = _page([
        _wl_row(1, "Sg. Batu (outlet)", "Gombak (WPKL)", "22/10/2026 19:00", "68.21", "60.00", "68.00", "68.50", "69.20"),
        _wl_row(2, "Sg. Klang di Lembah Keramat", "Kuala Lumpur", "22/10/2026 19:00", "44.99", "44.75", "45.17", "46.17", "47.17"),
        _wl_row(3, "Sg. Bunus (faulty)", "Kuala Lumpur", "22/10/2026 19:15", "0.00", "31.00", "35.00", "35.50", "36.00"),
        _wl_row(4, "Sg. Gombak (stale)", "Kuala Lumpur", "22/10/2026 08:30", "40.00", "25.00", "28.98", "29.98", "30.98"),
        _wl_row(5, "Sg. Kinta", "Kinta", "22/10/2026 19:00", "12.63", "9.0", "10.5", "11.2", "11.70"),
    ])
    rows = jw.parse_water_levels(page, NOW)
    assert [(r["station"], r["indicator"]) for r in rows] == [
        ("Sg. Batu (outlet)", "ALERT"), ("Sg. Klang di Lembah Keramat", "NORMAL"), ("Sg. Kinta", "DANGER")]
    assert rows[0]["district"] == "Gombak"  # "(WPKL)" suffix removed


def test_rainfall_parsed_and_no_data_marker_ignored():
    page = _page([
        _rf_row(1, "Lembah Keramat", "Kuala Lumpur", "22/10/2026 19:00:00", "45.5", "11.0"),
        _rf_row(2, "Pandan Indah", "Hulu Langat (WPKL)", "22/10/2026 19:00:00", "-9999.0", "-9999.0"),
        _rf_row(3, "Old gauge", "Kuala Lumpur", "21/10/2026 10:00:00", "80.0", "40.0"),
    ])
    rows = jw.parse_rainfall(page, NOW)
    assert [(r["station"], r["today_mm"], r["last_hour_mm"]) for r in rows] == [("Lembah Keramat", 45.5, 11.0)]


def _lv(station, district, indicator, level=70.0, alert=68.0):
    return {"station_id": station, "station": station, "district": district, "river": "Sg. Batu", "level_m": level,
            "normal_m": 60.0, "alert_m": alert, "warning_m": 68.5, "danger_m": 69.2, "indicator": indicator,
            "updated": (NOW - timedelta(minutes=10)).isoformat()}


def _rf(station, district, today, last_hour):
    return {"station_id": station, "station": station, "district": district, "today_mm": today,
            "last_hour_mm": last_hour, "updated": (NOW - timedelta(minutes=10)).isoformat()}


def test_kl_river_alert_plus_heavy_gauge_rain_is_an_observed_flood():
    out = jw.evaluate_state("WLH", [_lv("Sg. Batu", "Gombak", "ALERT"), _lv("Sg. Klang", "Kuala Lumpur", "NORMAL")],
                            [_rf("Lembah Keramat", "Kuala Lumpur", 78.0, 14.5)], AREAS, NOW.isoformat())
    [flood] = out
    assert flood["prediction_key"] == "observed_flood:W.p. Kuala Lumpur"
    assert flood["district"] == "Kuala Lumpur"  # one-district state: WPKL-filed Gombak station counts for KL
    assert flood["hazard_type"] == "Flood" and flood["projected_within_hours"] == 0.0
    assert flood["signals"]["basis"] == "observed" and flood["signals"]["worst_indicator"] == "ALERT"
    assert flood["hazard_score"] == 74  # alert line crossed + heavy rain since midnight agreeing


def test_cloudburst_at_a_gauge_is_an_observed_flash_flood():
    out = jw.evaluate_state("SEL", [], [_rf("Taman Desa Kundang", "Gombak", 50.0, 42.5)], AREAS, NOW.isoformat())
    [flash] = out
    assert flash["prediction_key"] == "observed_flash_flood:Selangor" and flash["district"] == "Gombak"
    assert flash["signals"]["gauge_rain_last_hour_mm"] == 42.5


def test_normal_rivers_and_light_rain_raise_nothing():
    assert jw.evaluate_state("WLH", [_lv("Sg. Klang", "Kuala Lumpur", "NORMAL")],
                             [_rf("Ampang", "Kuala Lumpur", 24.5, 6.5)], AREAS, NOW.isoformat()) == []


def test_danger_scores_higher_than_alert():
    alert = jw.evaluate_state("WLH", [_lv("A", "Kuala Lumpur", "ALERT")], [], AREAS, NOW.isoformat())[0]
    danger = jw.evaluate_state("WLH", [_lv("A", "Kuala Lumpur", "DANGER")], [], AREAS, NOW.isoformat())[0]
    assert danger["hazard_score"] > alert["hazard_score"] >= 55


def test_unreadable_state_marks_source_unavailable(monkeypatch):
    jw.clear_cache()
    monkeypatch.setattr(jw, "_fetch_state", lambda code: {"code": code, "levels": None if code == "KEL" else [],
                                                          "rain": []})
    monkeypatch.setattr("app.services.geo.administrative_area_service._cached_areas", lambda: tuple(AREAS))
    cands, ok = jw.compute_observed_candidates()
    assert cands == [] and ok is False  # so observed predictions are not expired this scan
    jw.clear_cache()


def test_current_site_markup_with_closed_rows_and_commented_cells():
    # Layout since the Oct 2026 redesign: plain <tr> rows, no data-th markers,
    # and a commented-out cell before the "since midnight" column.
    wl = ("<table><tbody id='waterlevel-data'><tr><td>1</td><td>0000391WL</td><td>SG. KEMBONG</td><td>KLANG</td>"
          "<td>Sungai Sembilang</td><td>Sg. Sembilang</td><td>22/10/2026 19:00:00</td>"
          "<td class='state-cell'><a href='#'>1.60</a></td><td>0.00</td><td>1.25</td><td>1.50</td><td>2.00</td></tr>"
          "</tbody></table>")
    rows = jw.parse_water_levels(wl, NOW)
    assert [(r["station"], r["level_m"], r["indicator"]) for r in rows] == [("SG. KEMBONG", 1.6, "WARNING")]

    days = "".join("<td>1.00</td>" for _ in range(6))
    rf = ("<table><tbody id='rainfall-data'><tr><td>1</td><td>0000391RF</td><td>SG. KEMBONG</td><td>KLANG</td>"
          f"<td>22/10/2026 19:00:00</td>{days}<!-- <td>99.00</td> -->"
          "<td class='graph'><a href='#'>35.00</a></td><td class='state-cell'>4.50</td></tr></tbody></table>")
    rows = jw.parse_rainfall(rf, NOW)
    assert [(r["station"], r["today_mm"], r["last_hour_mm"]) for r in rows] == [("SG. KEMBONG", 35.0, 4.5)]


# --------------------------------------------------------------------------- page format (real pages)
from pathlib import Path  # noqa: E402

import pytest  # noqa: E402

FIXTURES = Path(__file__).parent / "fixtures"
REAL_WL = (FIXTURES / "jps_waterlevel_pahang_2026-10-30.html").read_text(encoding="utf-8")
REAL_RF = (FIXTURES / "jps_rainfall_pahang_2026-10-30.html").read_text(encoding="utf-8")
SAVED_AT = datetime(2026, 10, 30, 20, 30, tzinfo=jw.MYT)


def test_real_jps_pages_parse():
    levels = jw.parse_water_levels(REAL_WL, SAVED_AT)
    rain = jw.parse_rainfall(REAL_RF, SAVED_AT)
    assert len(levels) >= 30 and all(r["alert_m"] is not None for r in levels)
    assert any(r["district"] == "Temerloh" for r in levels)
    assert len(rain) >= 80


def test_a_redesigned_or_empty_page_is_a_format_change_not_all_normal():
    redesigned = REAL_WL.replace("<td", "<div").replace("</td>", "</div>")
    with pytest.raises(jw.FormatChanged):
        jw.parse_water_levels(redesigned, SAVED_AT)
    with pytest.raises(jw.FormatChanged):
        jw.parse_rainfall("<table><tbody></tbody></table>", SAVED_AT)
    # Valid layout with only stale readings is "no fresh data", not a format change.
    assert jw.parse_water_levels(REAL_WL, SAVED_AT + timedelta(days=2)) == []


def test_format_change_makes_the_state_unavailable_and_is_reported(monkeypatch):
    monkeypatch.setattr(jw, "_get", lambda url: REAL_WL.replace("<td", "<div") if "waterlevel" in url else REAL_RF)
    state = jw._fetch_state("PHG")
    assert state["levels"] is None and state["format_changed"] is True
    jw.clear_cache()
    monkeypatch.setattr(jw, "JPS_PAGE", {"PHG": "Pahang"})
    jw.fetch_observations()
    assert jw.format_notes() == {"jps_gauges": "page format changed: Pahang"}
    _, all_ok = jw.compute_observed_candidates()
    assert all_ok is False  # Pahang's river predictions are kept, not expired
    jw.clear_cache()


def test_a_moved_page_falls_back_to_the_other_known_address(monkeypatch):
    import httpx

    def moved(url):
        if "aras-air-data" in url or "searchresultrainfall" in url:
            raise httpx.HTTPStatusError("gone", request=httpx.Request("GET", url), response=httpx.Response(404))
        return REAL_WL if "waterleveldata" in url else REAL_RF

    monkeypatch.setattr(jw, "_get", moved)
    state = jw._fetch_state("PHG")
    # Read from the fallback (the saved pages are too old for any reading to count as fresh).
    assert state["levels"] is not None and state["rain"] is not None and state["format_changed"] is False


def test_every_address_gone_is_reported_not_silently_normal(monkeypatch):
    import httpx

    def gone(url):
        raise httpx.HTTPStatusError("gone", request=httpx.Request("GET", url), response=httpx.Response(404))

    monkeypatch.setattr(jw, "_get", gone)
    state = jw._fetch_state("PHG")
    assert state["levels"] is None and state["rain"] is None and state["format_changed"] is True


def test_a_network_failure_is_unavailable_not_a_format_change(monkeypatch):
    def down(url):
        raise OSError("connection reset")

    monkeypatch.setattr(jw, "_get", down)
    state = jw._fetch_state("PHG")
    assert state["levels"] is None and state["format_changed"] is False
