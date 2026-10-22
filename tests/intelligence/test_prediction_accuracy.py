"""Early-warning accuracy: episodes, hits, misses, false alarms, warning time."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from app.services.intelligence import accuracy_service as acc

NOW = datetime(2026, 10, 22, 12, 0, tzinfo=UTC)
SINCE = NOW - timedelta(days=30)


def _v(key, hazard, state, at, status="active", version=1, score=70, promoted=None):
    return {"prediction_key": key, "version": version, "hazard_type": hazard, "state": state, "district": "D",
            "hazard_score": score, "status": status, "generated_at": at.isoformat(), "promoted_incident_id": promoted}


def _inc(id_, hazard, state, at, status="Verified"):
    return {"id": id_, "title": id_, "disaster_type": hazard, "state": state, "status": status,
            "occurred_at": at.isoformat()}


def _run(rows, incidents):
    return acc.evaluate(acc.episodes(rows), incidents, window_hours=72, since=SINCE, now=NOW)


def test_versions_split_into_episodes_at_expiry():
    t = NOW - timedelta(days=10)
    rows = [_v("flood:Kedah", "Flood", "Kedah", t, version=1),
            _v("flood:Kedah", "Flood", "Kedah", t + timedelta(hours=3), "expired", version=2),
            _v("flood:Kedah", "Flood", "Kedah", t + timedelta(days=4), version=3)]
    eps = acc.episodes(rows)
    assert len(eps) == 2 and eps[0]["status"] == "expired" and eps[1]["status"] == "active"


def test_hit_with_lead_time_and_flash_flood_counts_for_flood():
    t = NOW - timedelta(days=10)
    rows = [_v("flood:Kelantan", "Flood", "Kelantan", t, "expired")]
    r = _run(rows, [_inc("i1", "Flash Flood", "Kelantan", t + timedelta(hours=18))])
    assert r["overall"]["hits"] == 1 and r["overall"]["median_lead_hours"] == 18.0
    assert r["overall"]["detection_rate"] == 1.0


def test_kl_state_names_match_across_spellings():
    t = NOW - timedelta(days=5)
    rows = [_v("observed_flood:W.p. Kuala Lumpur", "Flood", "W.p. Kuala Lumpur", t, "expired")]
    r = _run(rows, [_inc("i1", "Flood", "Wilayah Persekutuan Kuala Lumpur", t + timedelta(hours=1))])
    assert r["overall"]["hits"] == 1
    assert r["by_source"][0]["source"] == "JPS gauges (observed)"


def test_miss_false_alarm_and_unconfirmed_incidents_ignored():
    t = NOW - timedelta(days=12)
    rows = [_v("landslide:Sabah", "Landslide", "Sabah", t, "expired")]
    incidents = [
        _inc("missed", "Flood", "Selangor", t),                       # no warning → miss
        _inc("rumour", "Landslide", "Sabah", t, status="Unverified"),  # not confirmed → ignored
        _inc("rejected", "Landslide", "Sabah", t, status="Rejected"),
    ]
    r = _run(rows, incidents)
    o = r["overall"]
    assert (o["hits"], o["misses"], o["false_alarms"]) == (0, 1, 1)
    assert o["false_alarm_rate"] == 1.0 and o["detection_rate"] == 0.0
    assert r["recent_misses"][0]["incident_id"] == "missed"


def test_recent_warning_stays_pending_until_its_window_passes():
    rows = [_v("haze:Perak", "Haze", "Perak", NOW - timedelta(hours=10), "expired")]
    assert _run(rows, [])["overall"]["pending"] == 1
    rows = [_v("haze:Perak", "Haze", "Perak", NOW - timedelta(hours=100), "expired")]
    assert _run(rows, [])["overall"]["false_alarms"] == 1


def test_officer_dismissal_counts_as_false_alarm_at_once():
    rows = [_v("fire:Sabah", "Forest Fire", "Sabah", NOW - timedelta(hours=2), "dismissed")]
    o = _run(rows, [])["overall"]
    assert o["false_alarms"] == 1 and o["dismissed"] == 1


def test_promoted_prediction_matches_its_incident():
    t = NOW - timedelta(days=3)
    rows = [_v("storm:Johor", "Severe Storm", "Johor", t, "promoted", promoted="inc-9")]
    # Logged a week later than the window, but it is the incident made from this warning.
    r = _run(rows, [_inc("inc-9", "Severe Storm", "Johor", t + timedelta(days=2))])
    assert r["overall"]["hits"] == 1
