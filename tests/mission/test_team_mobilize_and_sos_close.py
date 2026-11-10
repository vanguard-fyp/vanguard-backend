"""One team moves at a time; an SOS can join a live response or close with a reason."""

from __future__ import annotations

import pytest
from fastapi import HTTPException

from app.services.mission import mission_service as ms
from app.services.mobile import assistance_service as sos
from tests.conftest import AREA_ID, INCIDENT_ID, OFFICER_ID, TEAM_A, TEAM_B  # noqa: F401

MISSION = "77777777-7777-4777-8777-777777777777"
SOS = "88888888-8888-4888-8888-888888888888"
OFFICER = {"id": OFFICER_ID, "role": "NADMA Lead Officer", "name": "Officer A"}


@pytest.fixture()
def world(fake_db, monkeypatch):
    monkeypatch.setattr(ms, "require_supabase", lambda: fake_db, raising=False)
    monkeypatch.setattr(sos, "require_supabase", lambda: fake_db, raising=False)
    fake_db.tables["missions"] = [{"id": MISSION, "display_id": "MSN-1", "title": "M", "incident_id": INCIDENT_ID,
                                   "status": "Pending", "priority": "High"}]
    fake_db.tables["mission_assignments"] = [
        {"id": "a1", "mission_id": MISSION, "team_id": TEAM_A, "status": "Assigned"},
        {"id": "a2", "mission_id": MISSION, "team_id": TEAM_B, "status": "Assigned"},
    ]
    fake_db.tables["assistance_requests"] = [{"id": SOS, "display_id": "SOS-1", "status": "Acknowledged", "people_affected": 3}]
    return fake_db


def _status(db, aid):
    return next(a["status"] for a in db.tables["mission_assignments"] if a["id"] == aid)


def _team(db, tid):
    return next(t["status"] for t in db.tables["rescue_teams"] if t["id"] == tid)


def test_mobilizing_one_team_leaves_the_other_waiting(world):
    ms.mobilize_team(MISSION, TEAM_A, OFFICER)
    assert (_status(world, "a1"), _status(world, "a2")) == ("En Route", "Assigned")
    assert _team(world, TEAM_A) == "En Route" and _team(world, TEAM_B) == "Available"
    assert world.tables["missions"][0]["status"] == "In Progress"
    assert world.tables["incident_logs"][-1]["action"] == "Team Mobilized"


def test_a_team_cannot_be_mobilized_twice_or_on_a_finished_mission(world):
    ms.mobilize_team(MISSION, TEAM_A, OFFICER)
    with pytest.raises(HTTPException) as again:
        ms.mobilize_team(MISSION, TEAM_A, OFFICER)
    assert again.value.status_code == 409
    world.tables["missions"][0]["status"] = "Completed"
    with pytest.raises(HTTPException):
        ms.mobilize_team(MISSION, TEAM_B, OFFICER)


def test_saving_an_in_progress_mission_does_not_move_waiting_teams(world):
    ms.mobilize_team(MISSION, TEAM_A, OFFICER)
    ms.update_mission_status(MISSION, "In Progress", OFFICER)
    assert _status(world, "a2") == "Assigned"


def test_mission_level_moves_never_revive_withdrawn_teams(world):
    world.tables["mission_assignments"][1]["status"] = "Withdrawn"
    ms.update_mission_status(MISSION, "In Progress", OFFICER)
    assert (_status(world, "a1"), _status(world, "a2")) == ("En Route", "Withdrawn")
    ms.update_mission_status(MISSION, "Completed", OFFICER)
    assert (_status(world, "a1"), _status(world, "a2")) == ("Completed", "Withdrawn")


def _row(db):
    return db.tables["assistance_requests"][0]


def test_sos_links_to_a_response_that_has_a_team(world):
    out = sos.update_assistance_status(SOS, "Dispatched", linked_incident_id=INCIDENT_ID, current_user=OFFICER)
    assert out["status"] == "Dispatched" and _row(world)["linked_incident_id"] == INCIDENT_ID
    assert world.tables["incident_logs"][-1]["action"] == "SOS Linked"


def test_sos_cannot_link_where_no_team_is_active(world):
    world.tables["missions"][0]["status"] = "Completed"
    with pytest.raises(HTTPException) as err:
        sos.update_assistance_status(SOS, "Dispatched", linked_incident_id=INCIDENT_ID, current_user=OFFICER)
    assert err.value.status_code == 409 and _row(world)["status"] == "Acknowledged"


def test_closing_needs_a_reason_and_keeps_it(world):
    with pytest.raises(HTTPException) as err:
        sos.update_assistance_status(SOS, "Resolved", current_user=OFFICER)
    assert err.value.status_code == 422
    sos.update_assistance_status(SOS, "Resolved", current_user=OFFICER, closure_reason="Already rescued")
    assert (_row(world)["status"], _row(world)["closure_reason"]) == ("Resolved", "Already rescued")


def test_a_dispatched_sos_resolves_without_a_reason(world):
    _row(world)["status"] = "Dispatched"
    assert sos.update_assistance_status(SOS, "Resolved", current_user=OFFICER)["status"] == "Resolved"


def test_closing_still_works_before_the_column_exists(world, monkeypatch):
    real = sos._apply_sos_update
    calls = []

    class Table:
        def update(self, u):
            calls.append(u)
            if "closure_reason" in u:
                raise RuntimeError("column closure_reason does not exist")
            return world.table("assistance_requests").update(u)

    class Db:
        def table(self, name):
            return Table()

    result = real(Db(), SOS, "Acknowledged", {"status": "Cancelled", "closure_reason": "Other"})
    assert result.data and len(calls) == 2 and _row(world)["status"] == "Cancelled"
