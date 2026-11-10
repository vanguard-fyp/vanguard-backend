"""Wider events and fact-based evidence checks."""

from __future__ import annotations

from app.services.intelligence import credibility as cred
from app.services.intelligence import events
from tests.fakes import FakeSupabase


def _inc(i, state, district, lat, lng, *, typ="Flood", level="Level 1: District", hours=0, pop=0, sev="Medium"):
    return {"id": f"i{i}", "display_id": f"INC-{i}", "title": f"{typ} {district}", "type": typ, "state": state,
            "district": district, "lat": lat, "lng": lng, "occurred_at": f"2026-10-15T{hours:02d}:00:00+08:00",
            "disaster_level": level, "severity": sev, "affected_population": pop}


def test_several_low_incidents_across_states_form_one_federal_event():
    incs = [
        _inc(1, "Kelantan", "Kota Bharu", 6.12, 102.24, pop=3000),
        _inc(2, "Kelantan", "Pasir Mas", 6.05, 102.14, typ="Flash Flood", hours=5, pop=2000),
        _inc(3, "Terengganu", "Besut", 5.80, 102.55, hours=9, pop=4000, sev="High"),
        _inc(4, "Pahang", "Kuantan", 3.81, 103.33, hours=10, pop=5000),   # ~280 km from the others: separate
        _inc(5, "Kelantan", "Gua Musang", 4.88, 101.97, typ="Haze", pop=900),  # different hazard
    ]
    groups = events.group_incidents(incs)
    assert len(groups) == 1 and {m["id"] for m in groups[0]} == {"i1", "i2", "i3"}
    ev = events.summarise_event(groups[0], {"i1": {"priority_score": 41.0}, "i2": {"priority_score": 38.0},
                                            "i3": {"priority_score": 47.0}})
    assert ev["states"] == ["Kelantan", "Terengganu"]
    assert ev["suggested_level"] == "Level 3: Federal" and ev["declared_level"] == "Level 1: District"
    assert ev["under_declared"] is True
    assert ev["affected_people"] == 9000 and ev["highest_severity"] == "High"
    assert ev["combined_priority"] > ev["highest_single_priority"] == 47.0


def test_far_apart_or_days_apart_incidents_are_not_grouped():
    assert events.group_incidents([_inc(1, "Selangor", "Klang", 3.04, 101.45),
                                   _inc(2, "Johor", "Johor Bahru", 1.49, 103.74)]) == []
    a = _inc(1, "Selangor", "Klang", 3.04, 101.45)
    b = _inc(2, "Selangor", "Petaling", 3.10, 101.60)
    b["occurred_at"] = "2026-10-20T00:00:00+08:00"  # 5 days later
    assert events.group_incidents([a, b]) == []


def _db_with_role(role):
    db = FakeSupabase()
    db.tables["users"] = [{"id": "u1", "role": role}]
    db.tables["incidents"] = []
    return db


def test_an_officer_adds_some_marks_but_cannot_outweigh_the_facts():
    inc = {"id": "x", "source": "Agency Patrol", "reported_by_user_id": "u1", "lat": 3.1, "lng": 101.6,
           "occurred_at": "2026-10-15T00:00:00+00:00", "description": "Water rising at the junction near the market area.",
           "media_urls": [], "status": "Verified"}
    dry = {"rain_forecast": {"next_24h_mm": 0, "heavy_rain_threshold_mm_24h": 60}}
    officer = cred.assess_credibility(_db_with_role("Disaster Management Officer"), dict(inc), "flood", dry)
    citizen = cred.assess_credibility(_db_with_role("Citizen Reporter"), dict(inc), "flood", dry)
    src = next(s for s in officer["signals"] if s["key"] == "source")
    assert src["points"] == 10
    # An officer counts for something, but dry weather still stops it reading as genuine.
    assert officer["score"] == citizen["score"] + 10 and officer["verdict"] != "Likely genuine"
    # A form choice of "Sensor Alert" by a person is still that person's report, not a measurement.
    picked = cred.assess_credibility(_db_with_role("Disaster Management Officer"), {**inc, "source": "Sensor Alert"}, "flood", dry)
    assert next(s for s in picked["signals"] if s["key"] == "source")["points"] == 10
    feed = cred.assess_credibility(_db_with_role("Citizen Reporter"), {**inc, "source": "JPS Water Sensor", "reported_by_user_id": None}, "flood", dry)
    assert next(s for s in feed["signals"] if s["key"] == "source")["points"] == 20
