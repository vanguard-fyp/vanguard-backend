"""MET earthquake parsing, MET heatwave levels and monsoon-season reporting periods."""

from datetime import datetime, timedelta, timezone

import pytest
from fastapi import HTTPException

from app.services.analytics import analytics_service as a
from app.services.intelligence import met_hazards as m

MYT = timezone(timedelta(hours=8))
NOW = datetime(2026, 11, 12, 13, 0, tzinfo=MYT)


def _quake(local: str, km: str = "613km SE Semporna,Sabah", status: str = "NORMAL", **extra):
    return {"localdatetime": local, "magdefault": 5.5, "magtypedefault": "mb", "depth": 10.0,
            "location_original": "Somewhere", "n_distancemas": km, "status": status, "visible": True, **extra}


class TestEarthquakes:
    def test_keeps_last_seven_days_newest_first(self):
        rows = m.parse_quakes([
            _quake("2026-11-01T10:00:00"),  # 11 days ago: dropped
            _quake("2026-11-10T08:00:00"),
            _quake("2026-11-11T08:00:00"),
        ], NOW)
        assert [r["time"][:10] for r in rows] == ["2026-11-11", "2026-11-10"]

    def test_distance_and_near_flag(self):
        far, near = m.parse_quakes([
            _quake("2026-11-11T08:00:00", km="1,282km SE Semporna,Sabah"),
            _quake("2026-11-10T08:00:00", km="120km W Tawau,Sabah"),
        ], NOW)
        assert far["distance_km"] == 1282.0 and far["near_malaysia"] is False
        assert far["nearest_malaysian_town"] == "SE Semporna, Sabah"
        assert near["distance_km"] == 120.0 and near["near_malaysia"] is True

    def test_non_normal_status_is_a_threat(self):
        (row,) = m.parse_quakes([_quake("2026-11-11T08:00:00", status="TSUNAMI WARNING")], NOW)
        assert row["threat"] is True and row["status"] == "TSUNAMI WARNING"

    def test_hidden_events_skipped(self):
        assert m.parse_quakes([_quake("2026-11-11T08:00:00", visible=False)], NOW) == []

    def test_unknown_shape_raises(self):
        with pytest.raises(ValueError):
            m.parse_quakes({"data": []}, NOW)


class TestHeatLevel:
    @pytest.mark.parametrize("temps, level", [
        ([34.9, 36, 36, 36, 33], 1),        # Alert: 35+ for 3 days
        ([38, 38, 38, 30, 30], 2),          # Heatwave: 37+ for 3 days
        ([41, 41, 41, 41, 41], 3),          # Extreme: 40+ for 3 days
        ([41, 41, 30, 41, 41], 0),          # never 3 days in a row
        ([36, 36, None, 36, 36], 0),        # a missing day breaks the run
        ([39, 38, 41, 30, 30], 2),          # 37+ for 3 days, 40+ only once
    ])
    def test_three_consecutive_days(self, temps, level):
        assert m.heat_level(temps)[0] == level


class TestPeriods:
    def test_season_bounds(self):
        assert a._in_period(datetime(2025, 11, 1, tzinfo=MYT), "NEM2025")
        assert a._in_period(datetime(2026, 3, 31, 23, 0, tzinfo=MYT), "NEM2025")
        assert not a._in_period(datetime(2026, 4, 1, tzinfo=MYT), "NEM2025")
        assert not a._in_period(datetime(2025, 10, 31, tzinfo=MYT), "NEM2025")

    def test_calendar_year_unchanged(self):
        assert a._in_period(datetime(2026, 1, 1, tzinfo=MYT), "2026")
        assert not a._in_period(datetime(2025, 12, 31, tzinfo=MYT), "2026")

    def test_prior_and_labels(self):
        assert a.prior_period("NEM2025") == "NEM2024"
        assert a.prior_period("2026") == "2025"
        assert a.period_short_label("NEM2025") == "NEM 2025/26"
        assert a.period_label("NEM2025") == "NEM 2025/26 (Nov 2025 – Mar 2026)"
        assert a.period_label("2026") == "2026"

    def test_past_season_has_five_months(self):
        assert a._months_for("NEM2024") == ["Nov", "Dec", "Jan", "Feb", "Mar"]

    def test_bad_period_rejected(self):
        with pytest.raises(HTTPException) as exc:
            a.prior_period("next-year")
        assert exc.value.status_code == 422
