"""Officer notifications raised by events: who gets them, and that they never break the action."""

from __future__ import annotations

from app.services.intelligence import prediction_service
from app.services.mobile import assistance_service
from app.services.notification import officer_alerts
from app.services.resource import resource_service
from tests.conftest import OFFICER_ID

LEAD_ID = "11111111-1111-4111-8111-111111111111"
OFF_DUTY_ID = "22222222-2222-4222-8222-222222222222"
CITIZEN_ID = "33333333-3333-4333-8333-333333333333"


def _users(fake_db):
    fake_db.tables["users"] = [
        {"id": OFFICER_ID, "name": "Officer A", "role": "Disaster Management Officer", "status": "Active"},
        {"id": LEAD_ID, "name": "Lead", "role": "NADMA Lead Officer", "status": "Active"},
        {"id": OFF_DUTY_ID, "name": "Gone", "role": "Disaster Management Officer", "status": "Inactive"},
        {"id": CITIZEN_ID, "name": "Citizen", "role": "Citizen Reporter", "status": "Active"},
    ]
    fake_db.tables["notifications"] = []


def _recipients(fake_db):
    return sorted(n["user_id"] for n in fake_db.tables["notifications"])


def test_officers_with_the_permission_are_notified_except_the_actor(fake_db):
    _users(fake_db)
    sent = officer_alerts.notify_officers(
        "MANAGE_INCIDENTS", title="INC-1", message="m", type_="high", category="Incident", exclude_user_id=OFFICER_ID
    )
    assert sent == 1
    assert _recipients(fake_db) == [LEAD_ID]  # not the actor, not inactive, not citizens
    row = fake_db.tables["notifications"][0]
    assert row["is_read"] is False and row["type"] == "high" and row["created_at"].endswith("+08:00")


def test_a_failed_notification_never_raises(fake_db, monkeypatch):
    def broken():
        raise RuntimeError("database down")

    monkeypatch.setattr(officer_alerts, "require_supabase", broken)
    assert officer_alerts.notify_officers("MANAGE_INCIDENTS", title="t", message="m") == 0
    assert officer_alerts.notify_user(OFFICER_ID, title="t", message="m") == 0


def test_the_actor_is_not_told_about_their_own_action(fake_db):
    _users(fake_db)
    assert officer_alerts.notify_user(OFFICER_ID, title="t", message="m", exclude_user_id=OFFICER_ID) == 0
    assert officer_alerts.notify_user(None, title="t", message="m") == 0


def test_a_new_sos_reaches_the_dispatch_officers(fake_db):
    _users(fake_db)
    assistance_service._alert_new_sos(
        {"display_id": "SOS-2026-004", "request_type": "Medical", "people_affected": 3, "location": "Kg. Sireh", "priority": "Critical"}
    )
    assert _recipients(fake_db) == sorted([OFFICER_ID, LEAD_ID])
    n = fake_db.tables["notifications"][0]
    assert n["type"] == "critical" and n["link"] == officer_alerts.LINK_RESCUE and "3 people" in n["message"]


def test_resource_requests_go_to_approvers_then_back_to_the_requester(fake_db):
    _users(fake_db)
    req = {"display_id": "REQ-2026-009", "quantity_requested": 200, "unit": "boxes", "item_requested": "Food packs",
           "agency": "JKM", "urgency": "High", "requested_by_user_id": OFFICER_ID}
    resource_service._alert_request(req, "submitted", {"id": OFFICER_ID})
    assert _recipients(fake_db) == [LEAD_ID]

    fake_db.tables["notifications"] = []
    resource_service._alert_request(req, "rejected", {"id": LEAD_ID}, "Stock exhausted")
    assert _recipients(fake_db) == [OFFICER_ID]
    assert "Stock exhausted" in fake_db.tables["notifications"][0]["message"]


def test_officers_hear_about_an_early_warning_once_it_turns_high_risk(fake_db):
    _users(fake_db)
    pred = {"hazard_type": "Flood", "district": "Kota Bharu", "hazard_score": 86, "projected_within_hours": 12}
    prediction_service._alert_officers_of_prediction(pred, {"hazard_score": 70})
    assert len(fake_db.tables["notifications"]) == 2

    fake_db.tables["notifications"] = []
    prediction_service._alert_officers_of_prediction(pred, {"hazard_score": 85})  # already high: no repeat
    prediction_service._alert_officers_of_prediction({**pred, "hazard_score": 60}, None)  # below the line
    assert fake_db.tables["notifications"] == []
