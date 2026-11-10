"""Officer and early-warning marks in the credibility check; river data that keeps working."""

from __future__ import annotations

from datetime import timedelta

from agent.tools.weather import hazard_data
from agent.tools.weather.hazard_data import RiverDischarge
from app.services.base import get_myr_now
from app.services.intelligence import credibility as cred, hazard_evidence as hz
from tests.fakes import FakeSupabase

WET = {"rain_forecast": {"next_24h_mm": 80.0, "heavy_rain_threshold_mm_24h": 100.0}}
LONG = "Water has risen above the road near the market and several houses are affected now."


def _db(*predictions) -> FakeSupabase:
    db = FakeSupabase()
    db.tables["users"] = [{"id": "off", "role": "NADMA Lead Officer"}, {"id": "cit", "role": "Citizen Reporter"}]
    db.tables["incidents"] = []
    db.tables["hazard_predictions"] = list(predictions)
    return db


def _incident(**kw):
    return {"id": "i1", "title": "Flood", "description": LONG, "state": "Pahang", "district": "Kuantan", "lat": 3.8,
            "lng": 103.3, "occurred_at": get_myr_now().isoformat(), "source": "Agency Patrol",
            "reported_by_user_id": "off", "media_urls": [], **kw}


def _warning(**kw):
    return {"hazard_type": "Flood", "state": "Pahang", "district": "Kuantan", "status": "promoted", "hazard_score": 72,
            "generated_at": get_myr_now().isoformat(), "signals": {}, **kw}


def _points(out, key):
    return next((s["points"] for s in out["signals"] if s["key"] == key), None)


def test_officer_gets_marks_and_a_relayed_citizen_report_does_not():
    assert _points(cred.assess_credibility(_db(), _incident(), "flood", {}), "source") == 10
    relayed = _incident(source="Citizen Report (relayed by officer)")
    assert _points(cred.assess_credibility(_db(), relayed, "flood", {}), "source") == 0
    citizen = _incident(source="Citizen Report", reported_by_user_id="cit")
    assert _points(cred.assess_credibility(_db(), citizen, "flood", {}), "source") == 0


def test_incident_from_an_early_warning_is_likely_genuine():
    out = cred.assess_credibility(_db(_warning()), _incident(), "flood", {})
    assert _points(out, "early_warning") == 15
    assert out["score"] >= 65 and out["verdict"] == "Likely genuine"


def test_a_forecast_warning_does_not_double_count_the_same_weather():
    out = cred.assess_credibility(_db(_warning()), _incident(), "flood", WET)
    assert _points(out, "conditions") == 15 and _points(out, "early_warning") == 0
    measured = _warning(signals={"basis": "observed"})
    assert _points(cred.assess_credibility(_db(measured), _incident(), "flood", WET), "early_warning") == 15


def test_only_a_recent_warning_for_the_same_hazard_and_district_counts():
    old = (get_myr_now() - timedelta(days=5)).isoformat()
    for other in (_warning(generated_at=old), _warning(hazard_type="Haze"), _warning(district="Pekan"),
                  _warning(status="dismissed")):
        assert _points(cred.assess_credibility(_db(other), _incident(), "flood", {}), "early_warning") is None
    wide = _warning(district="Pekan", signals={"districts_affected": ["Pekan", "KUANTAN"]})
    assert _points(cred.assess_credibility(_db(wide), _incident(), "flood", {}), "early_warning") == 15


def _river(level):
    return RiverDischarge(dates=["a", "b"], discharge_m3s=[level, level], today_index=1, retrieved_at="x")


def test_a_point_with_no_river_uses_the_districts_main_river(monkeypatch):
    calls = []

    def fake(lat, lng, **_):
        calls.append((lat, lng))
        return None if len(calls) == 1 else _river(50.0)

    monkeypatch.setattr("agent.tools.weather.get_river_discharge", fake)
    monkeypatch.setattr("app.services.geo.administrative_area_service.resolve_area_for_point", lambda la, lo: {"id": "a"})
    monkeypatch.setattr("app.services.intelligence.climatology.river_point", lambda a: (3.9, 103.0))
    out = hz._river_near(3.8, 103.3, 7)
    assert calls[1] == (3.9, 103.0) and out.extra["read_at"] == "the district's main river"


def test_otherwise_the_largest_river_close_by_is_used(monkeypatch):
    monkeypatch.setattr("agent.tools.weather.get_river_discharge", lambda la, lo, **_: None)
    monkeypatch.setattr("app.services.geo.administrative_area_service.resolve_area_for_point", lambda la, lo: None)
    monkeypatch.setattr("agent.tools.weather.get_river_discharge_batch",
                        lambda pts, **_: [None, _river(5.0), _river(90.0), None, None, None, None, None])
    assert hz._river_near(3.8, 103.3, 7).discharge_m3s[0] == 90.0


class _Client:
    """Answers per request: an Exception raises, a list is the JSON body."""

    def __init__(self, answers):
        self.answers = list(answers)

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def get(self, url, params):
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return type("R", (), {"raise_for_status": lambda s: None, "json": lambda s: answer})()


def _batch(monkeypatch, answers, n):
    monkeypatch.setattr(hazard_data, "_BATCH", 1)
    monkeypatch.setattr(hazard_data, "_BATCH_RETRY_SECONDS", 0)
    monkeypatch.setattr(hazard_data.httpx, "Client", lambda **_: _Client(answers))
    return hazard_data._batched([(1.0, 2.0)] * n, "u", lambda a, b: {}, lambda body: body["v"])


def test_one_failed_request_is_retried_and_never_blanks_the_rest(monkeypatch):
    boom = OSError("429")
    assert _batch(monkeypatch, [boom, [{"v": 1}], [{"v": 2}]], 2) == [1, 2]  # retried
    assert _batch(monkeypatch, [boom, boom, [{"v": 2}]], 2) == [None, 2]  # only its own location lost
    assert _batch(monkeypatch, [boom, boom, boom, boom], 2) is None  # service really down
