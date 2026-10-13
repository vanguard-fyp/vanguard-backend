"""Unit tests for rescue recommendation / drafting / persistence (task 10.3).

Validates: Requirements 3.6, 3.10, 3.11, 3.12, 3.13, 13.3

No network or DB access occurs:

- ``run_rescue`` is exercised with ``resources.get_teams`` monkeypatched to
  return ``[]`` (no available teams), so the accessibility node — which would
  otherwise call OSRM — never runs, and the "no suitable team" path is taken
  with no recommendation built.
- The null-incident-coordinate path is exercised the same way and asserts an
  error result with no recommendation.
- The three new nodes (``recommend_team``, ``draft_mission``,
  ``build_recommendation``) are
  also tested directly over hand-built state so personnel + confidence
  computation is verified in code without touching Gemini or Supabase.
"""

from __future__ import annotations

import uuid

from agent.nodes.rescue.draft_mission import draft_mission
from agent.nodes.rescue.build_recommendation import build_recommendation
from agent.nodes.rescue.recommend_team import recommend_team
from agent.state.rescue_state import RescueState

TEAM_ID = str(uuid.uuid4())
INCIDENT_ID = str(uuid.uuid4())


# ---------------------------------------------------------------------------
# run_rescue end-to-end (no DB, no network)
# ---------------------------------------------------------------------------


def test_run_rescue_no_available_teams_returns_no_suitable_team(monkeypatch) -> None:
    """Empty team roster → error naming no suitable team, no recommendation."""
    import agent.tools.resources as resources

    monkeypatch.setattr(resources, "get_deployable_teams", lambda: [])

    from agent.agents.rescue_agent import run_rescue

    result = run_rescue(
        {"id": INCIDENT_ID, "lat": 3.14, "lng": 101.69, "severity": "High"},
        thread_id="t-no-teams",
    )

    assert result.recommended_team_id is None
    assert result.recommended_personnel is None
    assert result.recommendation is None  # nothing persisted (Req 3.12)
    assert result.error is not None
    assert "no suitable" in result.error.lower()


def test_run_rescue_invalid_incident_coords_returns_error(monkeypatch) -> None:
    """Null incident coordinates → structured error, no recommendation (Req 3.7)."""
    import agent.tools.resources as resources

    # One otherwise-valid team is available, but the incident coords are bad.
    monkeypatch.setattr(
        resources,
        "get_deployable_teams",
        lambda: [
            {"id": TEAM_ID, "lat": 3.1, "lng": 101.6, "personnel_count": 8,
             "available_personnel": 8, "eligible": True}
        ],
    )

    from agent.agents.rescue_agent import run_rescue

    result = run_rescue(
        {"id": INCIDENT_ID, "lat": None, "lng": None, "severity": "Critical"},
        thread_id="t-bad-coords",
    )

    assert result.recommended_team_id is None
    assert result.recommended_personnel is None
    assert result.recommendation is None
    assert result.error is not None


# ---------------------------------------------------------------------------
# recommend_team node (Req 3.11, 3.12)
# ---------------------------------------------------------------------------


def test_recommend_team_picks_top_ranked() -> None:
    state: RescueState = {
        "ranked": [
            {"id": TEAM_ID, "composite_score": 0.9, "distance_km": 2.0},
            {"id": str(uuid.uuid4()), "composite_score": 0.4, "distance_km": 9.0},
        ]
    }
    result = recommend_team(state)

    assert result["recommended_team_id"] == TEAM_ID
    assert result["recommended_team"]["composite_score"] == 0.9
    assert result.get("no_suitable_team") is False


def test_recommend_team_flags_no_suitable_when_empty() -> None:
    state: RescueState = {"ranked": []}
    result = recommend_team(state)

    assert result["recommended_team_id"] is None
    assert result.get("no_suitable_team") is True
    assert result["errors"]


def test_recommend_team_empty_from_coordinate_error_sets_no_marker() -> None:
    """An empty ranking caused by a coordinate error keeps its own error only."""
    state: RescueState = {"ranked": [], "coordinate_error": "bad incident coords"}
    result = recommend_team(state)

    assert result["recommended_team_id"] is None
    assert result.get("no_suitable_team") is not True


# ---------------------------------------------------------------------------
# draft_mission node — personnel computed in code (Req 3.6)
# ---------------------------------------------------------------------------


def test_draft_mission_personnel_clamped_to_team_size(monkeypatch) -> None:
    """recommended_personnel is clamped into [1, personnel_count]."""
    # Force the LLM path to fail so the deterministic fallback is used (offline).
    import agent.models.llm as llm

    def _boom(*_a, **_k):
        raise RuntimeError("offline: no Gemini")

    monkeypatch.setattr(llm, "generate_text", _boom)

    state: RescueState = {
        "incident": {"id": INCIDENT_ID, "required_personnel": 50, "title": "Flood"},
        "recommended_team": {"id": TEAM_ID, "personnel_count": 8, "name": "Alpha"},
    }
    result = draft_mission(state)

    # Need (50) exceeds team size (8) → clamp to 8.
    assert result["recommended_personnel"] == 8
    assert result["mission_title"]
    assert result["mission_objective"]


def test_draft_mission_personnel_minimum_one(monkeypatch) -> None:
    import agent.models.llm as llm

    monkeypatch.setattr(
        llm, "generate_text", lambda *_a, **_k: (_ for _ in ()).throw(RuntimeError())
    )

    state: RescueState = {
        "incident": {"id": INCIDENT_ID, "title": "Landslide"},  # no need declared
        "recommended_team": {"id": TEAM_ID, "personnel_count": 0, "name": "Bravo"},
    }
    result = draft_mission(state)

    # Even a zero/unknown roster yields at least 1.
    assert result["recommended_personnel"] == 1


def test_draft_mission_noop_without_recommended_team() -> None:
    state: RescueState = {"incident": {"id": INCIDENT_ID}}
    result = draft_mission(state)

    assert "recommended_personnel" not in result


# ---------------------------------------------------------------------------
# build_recommendation node — confidence in code, never writes to the DB (Req 3.10, 13.3)
# ---------------------------------------------------------------------------


def test_build_recommendation_record() -> None:
    """Structured recommendation built in code; nothing is written to the DB."""
    state: RescueState = {
        "incident": {"severity": "Critical"},  # note: no id
        "recommended_team": {"id": TEAM_ID, "composite_score": 0.84},
        "mission_title": "Rescue response",
        "mission_objective": "Deploy team to the affected area.",
    }
    result = build_recommendation(state)

    rec = result["recommendation"]
    assert rec is not None
    assert rec.entity_type == "team"
    assert str(rec.entity_id) == TEAM_ID
    assert rec.rationale  # non-empty (schema enforced)
    # confidence derived in code: round(0.84 * 100) = 84
    assert rec.confidence == 84
    assert rec.risk_level == "Critical"
    assert rec.model_used  # configured default model name


def test_build_recommendation_confidence_clamped_to_0_100() -> None:
    state: RescueState = {
        "incident": {"severity": "Low"},
        "recommended_team": {"id": TEAM_ID, "composite_score": 1.5},  # > 1.0
    }
    result = build_recommendation(state)

    assert result["recommendation"].confidence == 100
    assert result["recommendation"].risk_level == "Low"


def test_build_recommendation_noop_without_recommended_team() -> None:
    state: RescueState = {"incident": {"id": INCIDENT_ID}}
    result = build_recommendation(state)

    assert result.get("recommendation") is None
