"""Canonical incident analysis pipeline: orchestration, persistence, failure safety."""

from __future__ import annotations

import copy

import pytest
from fastapi.testclient import TestClient

import app.main  # noqa: F401 — load every module so the fixture can patch them
from app.services.intelligence import deterministic as det
from app.services.intelligence import pipeline
from app.services.intelligence import repository as repo
from app.services.intelligence.reasoning import find_unsupported_numbers
from tests.conftest import AREA_ID, INCIDENT_ID, OFFICER_ID, TEAM_A


@pytest.fixture
def authenticated_officer_client(fake_db):
    from app.core.security import get_current_user
    app.main.app.dependency_overrides[get_current_user] = lambda: {
        'id': OFFICER_ID, 'role': 'NADMA Lead Officer', 'name': 'Test officer', 'status': 'Active',
    }
    yield TestClient(app.main.app)
    app.main.app.dependency_overrides.pop(get_current_user, None)

FACT_COLUMNS = (
    "title", "severity", "status", "description", "location", "state", "district", "lat", "lng",
    "affected_population", "casualties_count", "infrastructure_damage", "accessibility_score",
    "weather_condition", "field_verification", "media_urls",
)


def _facts(db):
    row = db.tables["incidents"][0]
    return {k: copy.deepcopy(row.get(k)) for k in FACT_COLUMNS}


def _run(db, trigger="manual_reassess", **kw):
    model, created = pipeline.request_assessment(INCIDENT_ID, trigger=trigger, **kw)
    assert created
    return pipeline.run_assessment(model.id)


# --------------------------------------------------------------------------- 1
def test_pipeline_persists_structured_assessment_without_touching_facts(fake_db, externals):
    before = _facts(fake_db)
    result = _run(fake_db)

    assert result is not None
    assert result.status == "completed", result.stage_status
    assert _facts(fake_db) == before, "factual incident columns must never be modified"
    # AI score mirrored into the AI column only.
    assert fake_db.tables["incidents"][0]["ai_priority_score"] == result.priority_score

    row = fake_db.tables["incident_assessments"][0]
    assert row["status"] == "completed" and row["version"] == 1
    assert 0 <= row["priority_score"] <= 100
    assert 0 <= row["confidence_score"] <= 100
    # Unknown facts excluded from scoring and visible as substitutions/assumptions.
    assert row["scoring"]["input_sources"]["affected_population"] == "calculated"
    # Urgency comes from the declared disaster level, not a silent default.
    assert row["scoring"]["input_sources"]["urgency"] == "reported"
    assert not any("urgency" in s for s in row["scoring"]["substitutions"])
    # Factor breakdown: 7 aspects, points add up to the score, provenance per factor.
    factors = {f["key"]: f for f in row["scoring"]["factors"]}
    assert len(factors) == 7
    assert abs(sum(f["points"] for f in factors.values()) - row["priority_score"]) <= 1
    assert factors["urgency"]["input"] == "High" and factors["urgency"]["source"] == "reported"
    assert factors["population"]["source"] == "calculated"
    # Projection starts from the modelled figure because no population was reported.
    assert row["forecast"]["baseline_source"] == "modelled"
    # Population from canonical admin area, not a hard-coded table.
    assert row["population"]["administrative_area_id"] == AREA_ID
    assert row["population"]["resolution"] == "polygon"
    assert row["population"]["estimated_exposed_population"] > 0
    assert row["population"]["reported_affected_population"] is None
    # Provenance recorded.
    keys = {e["key"] for e in row["evidence"]}
    assert {"incident", "administrative_area", "weather_forecast", "rescue_capacity"} <= keys
    assert row["model_metadata"]["pipeline"] == "incident-intel-v2"
    # Rescue suggestion is advisory and covers need from deployable teams.
    rescue = row["rescue_recommendation"]
    assert rescue["advisory_only"] is True
    assert rescue["suggested_teams"] and rescue["suggested_teams"][0]["team_id"] in {TEAM_A, "55555555-5555-4555-8555-555555555555"}
    # Nothing dispatched.
    assert fake_db.tables["missions"] == [] and fake_db.tables["mission_assignments"] == []


# --------------------------------------------------------------------------- 2
def test_llm_failure_marks_partial_and_keeps_facts(fake_db, externals):
    externals["llm_error"] = RuntimeError("gemini down")
    before = _facts(fake_db)
    result = _run(fake_db)
    assert result.status == "partial"
    assert result.impact_analysis["status"] == "failed"
    assert result.decision_recommendation["recommended_action"] is None
    assert _facts(fake_db) == before


def test_weather_unavailable_is_explicit_not_zero(fake_db, externals):
    externals["hourly"] = None
    result = _run(fake_db)
    assert result.stage_status["weather"] == "unavailable"
    assert result.forecast["status"] == "unavailable"
    assert result.forecast["points"] == []
    assert any("Weather forecast unavailable" in u for u in result.uncertainty)


def test_internal_exception_fails_run_but_not_incident(fake_db, externals, monkeypatch):
    before = _facts(fake_db)
    monkeypatch.setattr(det, "build_population_block", lambda *a, **k: (_ for _ in ()).throw(ValueError("boom")))
    result = _run(fake_db)
    assert result.status == "failed"
    assert "incident record is unchanged" in (result.error or "")
    assert _facts(fake_db) == before
    assert fake_db.tables["incidents"][0]["ai_priority_score"] is None


# --------------------------------------------------------------------------- 3
def test_duplicate_requests_reuse_active_run(fake_db, externals):
    first, created1 = pipeline.request_assessment(INCIDENT_ID, trigger="incident_created")
    second, created2 = pipeline.request_assessment(INCIDENT_ID, trigger="manual_reassess")
    assert created1 and not created2
    assert first.id == second.id
    assert len(fake_db.tables["incident_assessments"]) == 1


def test_idempotency_key_returns_same_run_after_completion(fake_db, externals):
    m1, c1 = pipeline.request_assessment(INCIDENT_ID, trigger="manual_reassess", idempotency_key="k-1")
    pipeline.run_assessment(m1.id)
    m2, c2 = pipeline.request_assessment(INCIDENT_ID, trigger="manual_reassess", idempotency_key="k-1")
    assert c1 and not c2 and m1.id == m2.id
    m3, c3 = pipeline.request_assessment(INCIDENT_ID, trigger="manual_reassess", idempotency_key="k-2")
    assert c3 and m3.version == 2


def test_run_cannot_be_executed_twice(fake_db, externals):
    model, _ = pipeline.request_assessment(INCIDENT_ID, trigger="manual_reassess")
    assert pipeline.run_assessment(model.id) is not None
    assert pipeline.run_assessment(model.id) is None  # already claimed/finished


def test_stale_processing_run_is_failed_and_new_run_allowed(fake_db, externals):
    fake_db.tables["incident_assessments"].append(
        {"id": "stale", "incident_id": INCIDENT_ID, "version": 1, "status": "processing",
         "trigger": "incident_created", "created_at": "2020-01-01T00:00:00+00:00"}
    )
    model, created = pipeline.request_assessment(INCIDENT_ID, trigger="manual_reassess")
    assert created and model.version == 2
    assert fake_db.tables["incident_assessments"][0]["status"] == "failed"


def test_unchanged_facts_do_not_retrigger_on_update(fake_db, externals):
    _run(fake_db)
    model, created = pipeline.request_assessment(INCIDENT_ID, trigger="incident_updated")
    assert not created and model.version == 1


# --------------------------------------------------------------------------- 4
def test_forecast_horizons_and_no_extrapolation():
    block = det.build_forecast_block(
        hazard="Flood", exposed_now=1000, district_population=5000,
        hourly_times=[f"t{h}" for h in range(10)], hourly_precip=[6.0] * 10,
        reference_rainfall_mm=60.0,
    )
    hours = [p.hour_offset for p in block.points]
    assert hours == [0, 3, 6]  # 12/24/48/72 not covered by a 10-hour series
    assert block.unavailable_horizons == [12, 24, 48, 72]
    assert block.points[0].estimated_exposed_population == 1000
    assert block.points[1].cumulative_precip_mm == 18.0
    assert block.points[1].estimated_exposed_population == 1300  # 1000 × (1 + 18/60)
    assert block.horizon_hours == 6


def test_forecast_capped_at_district_population():
    block = det.build_forecast_block(
        hazard="Flood", exposed_now=4000, district_population=5000,
        hourly_times=None, hourly_precip=[60.0] * 72, reference_rainfall_mm=60.0,
    )
    assert max(p.estimated_exposed_population for p in block.points) == 5000


def test_non_weather_hazard_has_no_trajectory():
    block = det.build_forecast_block(
        hazard="Earthquake", exposed_now=4000, district_population=5000,
        hourly_times=None, hourly_precip=[1.0] * 72,
    )
    assert block.status == "unavailable" and block.points == []


def test_exposure_requires_all_inputs():
    assert det.estimate_exposed_population(district_population=None, district_area_km2=100, radius_km=1) is None
    assert det.estimate_exposed_population(district_population=10000, district_area_km2=None, radius_km=1) is None
    # density 100/km², π km² → 314
    assert det.estimate_exposed_population(district_population=10000, district_area_km2=100, radius_km=1) == 314


def test_unknown_location_is_insufficient_evidence(fake_db, externals):
    inc = fake_db.tables["incidents"][0]
    inc.update({"lat": 1.0, "lng": 118.9, "state": "Nowhere", "district": "Nowhere"})
    result = _run(fake_db)
    assert result.population["status"] == "insufficient_evidence"
    assert result.estimated_affected_population is None


# --------------------------------------------------------------------------- 5
def test_unsupported_llm_numbers_are_flagged(fake_db, externals):
    externals["llm"] = {
        "impact_summary": "About 12,345 people are trapped.",
        "key_impacts": [], "access_considerations": [],
        "recommended_action": "Evacuate.", "action_rationale": "Severity high.",
        "urgency": "Immediate", "uncertainties": [], "missing_evidence": [],
    }
    result = _run(fake_db)
    assert result.impact_analysis["status"] == "flagged"
    assert any("12,345" in f for f in result.validation_flags)


def test_find_unsupported_numbers_allows_evidence_values():
    assert find_unsupported_numbers(["Priority 72 with 1,234 exposed"], {"p": 72, "e": 1234}) == []
    assert find_unsupported_numbers(["99 casualties"], {"p": 72}) == ["99"]


# --------------------------------------------------------------------------- 6
def test_create_incident_endpoint_queues_and_runs_pipeline(fake_db, externals, authenticated_officer_client):
    client = authenticated_officer_client
    payload = {
        "title": "Flash flood near market", "type": "Flood", "location": "Pasar Siti Khadijah",
        "state": "Kelantan", "district": "Kota Bharu", "coordinates": [6.13, 102.24],
        "severity": "High", "description": "Water rising fast",
        "field_verification": {"affected_population": "unknown", "accessibility_score": "unknown"},
    }
    res = client.post("/api/v1/incidents", json=payload)
    assert res.status_code == 201, res.text
    body = res.json()
    assert body["analysis"]["status"] == "queued"
    assert body["ai_priority_score"] is None  # never client- or default-populated
    new_id = body["id"]
    rows = [r for r in fake_db.tables["incident_assessments"] if r["incident_id"] == new_id]
    assert len(rows) == 1 and rows[0]["status"] in ("completed", "partial")  # background task ran

    got = client.get(f"/api/v1/incidents/{new_id}/assessment").json()
    assert got["last_usable"]["id"] == rows[0]["id"]
    assert got["priority_rank"] is not None


def test_create_rejects_inline_base64_media(fake_db, externals, authenticated_officer_client):
    client = authenticated_officer_client
    res = client.post("/api/v1/incidents", json={
        "title": "x", "type": "Flood", "location": "y", "coordinates": [6.1, 102.2],
        "description": "z", "media_urls": ["data:image/png;base64,AAAA"],
    })
    assert res.status_code == 422


def test_reassess_endpoint_is_idempotent(fake_db, externals, authenticated_officer_client):
    client = authenticated_officer_client
    h = {"Idempotency-Key": "abc"}
    r1 = client.post(f"/api/v1/incidents/{INCIDENT_ID}/assessment", headers=h)
    r2 = client.post(f"/api/v1/incidents/{INCIDENT_ID}/assessment", headers=h)
    assert r1.status_code == 202 and r2.status_code == 200
    assert r1.json()["id"] == r2.json()["id"]
    assert len(fake_db.tables["incident_assessments"]) == 1


def test_overview_ranks_by_backend_score_with_stable_ties(fake_db, externals):
    from app.services.intelligence.overview import rank_items

    incs = [
        {"id": "a", "display_id": "INC-2", "occurred_at": "2026-10-01"},
        {"id": "b", "display_id": "INC-1", "occurred_at": "2026-10-01"},
        {"id": "c", "display_id": "INC-3", "occurred_at": "2026-09-01"},
        {"id": "d", "display_id": "INC-4", "occurred_at": "2026-10-05"},
    ]
    a = {
        "a": {"status": "completed", "priority_score": 70, "confidence_score": 80},
        "b": {"status": "completed", "priority_score": 70, "confidence_score": 80},
        "c": {"status": "partial", "priority_score": 90, "confidence_score": 10},
        "d": {"status": "failed", "priority_score": None},
    }
    out = [(i["id"], r) for i, _, r in rank_items(incs, a)]
    assert out == [("c", 1), ("b", 2), ("a", 3), ("d", None)]


def test_repository_marks_old_assessment_stale():
    m = repo.to_model({"id": "x", "incident_id": "y", "version": 1, "status": "completed",
                       "trigger": "t", "completed_at": "2020-01-01T00:00:00+00:00"})
    assert m.is_stale


@pytest.mark.parametrize("officer", [OFFICER_ID])
def test_rescue_suggestion_respects_capacity(fake_db, externals, officer):
    # Commit 10 of TEAM_A's 12 people to another open mission.
    fake_db.tables["missions"].append({"id": "m-other", "status": "In Progress"})
    fake_db.tables["mission_assignments"].append(
        {"id": "a1", "mission_id": "m-other", "team_id": TEAM_A, "status": "On Scene", "assigned_personnel": 10}
    )
    result = _run(fake_db)
    teams = {t["team_id"]: t for t in result.rescue_recommendation["suggested_teams"]}
    assert TEAM_A in teams, teams
    assert teams[TEAM_A]["available_personnel"] == 2
    assert teams[TEAM_A]["recommended_personnel"] <= 2
    need = result.rescue_recommendation["required_personnel"]
    assert result.rescue_recommendation["covered_personnel"] + result.rescue_recommendation["shortfall_personnel"] == need


def test_assess_pending_queues_only_unassessed_incidents(fake_db, externals):
    from app.core.security import get_current_user

    officer = {"id": OFFICER_ID, "name": "Officer A", "role": "NADMA Lead Officer", "agency": "NADMA"}
    app.main.app.dependency_overrides[get_current_user] = lambda: officer
    try:
        client = TestClient(app.main.app)
        first = client.post("/api/v1/intelligence/assess-pending").json()
        assert first["queued"] == 1  # the seeded incident had no assessment
        rows = fake_db.tables["incident_assessments"]
        assert len(rows) == 1 and rows[0]["status"] in ("completed", "partial")  # ran in the background
        assert rows[0]["trigger"] == "manual_reassess"
        second = client.post("/api/v1/intelligence/assess-pending").json()
        assert second == {"queued": 0, "skipped": 1, "limit": 50}
    finally:
        app.main.app.dependency_overrides.clear()


def test_unreadable_team_data_degrades_the_rescue_stage_not_the_assessment(fake_db, externals, monkeypatch):
    from fastapi import HTTPException

    def down():
        raise HTTPException(status_code=503, detail="Operational data is temporarily unavailable")

    monkeypatch.setattr("agent.tools.resources.get_deployable_teams", down)
    result = _run(fake_db)
    # One stage without data makes the run "partial"; before the fix it was "failed".
    assert result is not None and result.status == "partial", result.stage_status
    assert result.stage_status["rescue"] == "unavailable"
    assert result.rescue_recommendation["suggested_teams"] == []
    assert result.rescue_recommendation["reason"] == "Rescue team data could not be read."
    assert any("could not be read" in u for u in result.uncertainty)
