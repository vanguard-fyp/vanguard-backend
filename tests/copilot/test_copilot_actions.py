"""Copilot action drafts: checked against live data, never executed by the copilot."""

from __future__ import annotations

import agent.tools.disaster as disaster
import agent.tools.intelligence as intel
import agent.tools.resources as resources
from agent.models import llm
from agent.workflows import copilot as copilot_wf

INCIDENT = {"id": "11111111-1111-4111-8111-111111111111", "display_id": "INC-2026-001", "status": "Verified",
            "severity": "High", "title": "Flood at Kampung Sireh", "state": "Kelantan", "district": "Kota Bharu"}
TEAM = {"id": "44444444-4444-4444-8444-444444444444", "display_id": "TEAM-BOMBA-001", "name": "BOMBA Kota Bharu",
        "agency": "BOMBA", "personnel_count": 12, "status": "Available"}


def _tools(monkeypatch) -> None:
    monkeypatch.setattr(disaster, "get_incidents", lambda filters=None: [dict(INCIDENT)])
    monkeypatch.setattr(resources, "get_teams", lambda status=None: [dict(TEAM)])
    monkeypatch.setattr(resources, "get_pending_requests", lambda status="Pending Approval": [])
    monkeypatch.setattr(resources, "get_low_inventory", lambda statuses=("Critical", "Low Stock"): [])
    monkeypatch.setattr(intel, "get_latest_assessments", lambda ids: {})
    monkeypatch.setattr(intel, "get_hazard_predictions", lambda limit=20: [])
    monkeypatch.setattr(intel, "get_prediction_scan_status", lambda: {})
    monkeypatch.setattr(intel, "get_wider_events", lambda: [])
    monkeypatch.setattr(intel, "get_active_missions", lambda: [])
    monkeypatch.setattr(intel, "get_recent_announcements", lambda limit=5: [])


def _turn(monkeypatch, action: dict, reply: str = "I drafted it; please review and approve below.") -> dict:
    monkeypatch.setattr(llm, "generate_structured", lambda prompt, schema, **_k: schema.model_validate(
        {"decision": "propose_action", "reply": reply, "action": action}))
    return copilot_wf.run_agent_copilot_chat("prepare it", current_user={"id": "u1", "role": "NADMA Lead Officer"})


def test_mission_draft_resolves_the_incident_and_team_ids(monkeypatch, fake_db) -> None:
    _tools(monkeypatch)
    out = _turn(monkeypatch, {"type": "mission", "incident": "INC-2026-001", "team_ids": ["TEAM-BOMBA-001"],
                              "objective": "Evacuate riverside homes"})
    p = out["proposal"]
    assert p["type"] == "mission" and p["incident_id"] == INCIDENT["id"]
    assert p["teams"] == [{"team_id": TEAM["id"], "display_id": "TEAM-BOMBA-001", "name": "BOMBA Kota Bharu",
                           "agency": "BOMBA", "personnel": 12}]
    assert p["priority"] == "High"  # the incident's severity when the draft gives none
    assert out["guardrail"] == "allow" and out["suggestions"] == []


def test_a_team_that_is_not_available_becomes_a_question_not_a_card(monkeypatch, fake_db) -> None:
    _tools(monkeypatch)
    out = _turn(monkeypatch, {"type": "mission", "incident": "INC-2026-001", "team_ids": ["TEAM-X-999"],
                              "objective": "Evacuate riverside homes"})
    assert out["proposal"] is None and out["guardrail"] == "clarify"
    assert "TEAM-X-999" in out["reply"]


def test_broadcast_targets_the_incident_area_and_rejects_invented_figures(monkeypatch, fake_db) -> None:
    _tools(monkeypatch)
    ok = _turn(monkeypatch, {"type": "announcement", "incident": "INC-2026-001", "title": "Flood warning",
                             "content": "Flooding near Kampung Sireh. Move to higher ground now."})
    p = ok["proposal"]
    assert (p["target_state"], p["target_districts"], p["target_type"]) == ("Kelantan", ["Kota Bharu"], "District")
    assert p["category"] == "Emergency Alert" and p["severity"] == "High"

    bad = _turn(monkeypatch, {"type": "announcement", "incident": "INC-2026-001", "title": "Flood warning",
                              "content": "About 4500 people must evacuate."})
    assert bad["proposal"] is None and "safety check" in bad["reply"]


def test_sitrep_needs_an_active_incident(monkeypatch, fake_db) -> None:
    _tools(monkeypatch)
    assert _turn(monkeypatch, {"type": "sitrep", "incident": "INC-2026-001"})["proposal"] == {
        "type": "sitrep", "incident_id": INCIDENT["id"], "incident_display_id": "INC-2026-001",
        "incident_title": "Flood at Kampung Sireh"}
    missing = _turn(monkeypatch, {"type": "sitrep", "incident": "INC-1999-404"})
    assert missing["proposal"] is None and "not an active incident" in missing["reply"]
