"""The action log says what really changed, including the new description."""

from __future__ import annotations

from app.models.incident import IncidentUpdate
from app.services.incident import incident_service as svc
from tests.conftest import INCIDENT_ID

CURRENT = {"title": "Flood at Kampung Sireh", "severity": "High", "status": "Verified", "description": "River overflow into houses."}


def _edit(fake_db, **changes):
    svc.update_incident(INCIDENT_ID, IncidentUpdate(**{**CURRENT, **changes}))
    return fake_db.tables["incident_logs"][-1]


def test_a_new_description_appears_in_the_log(fake_db):
    log = _edit(fake_db, description="Water now   at roof level · two families trapped")
    assert log["action"] == "Incident Updated"
    assert log["detail"] == "Description: Water now at roof level - two families trapped"


def test_unchanged_fields_are_not_logged(fake_db):
    log = _edit(fake_db, casualties_count=2)  # same as the record
    assert log["detail"] == "Record updated" and log["action"] == "Incident Updated"


def test_only_a_real_severity_change_is_called_one(fake_db):
    log = _edit(fake_db, severity="Critical")
    assert log["action"] == "Severity Changed" and log["detail"] == "Severity: Critical"


def test_a_long_description_is_clipped():
    assert len(svc._log_value(None, "description", "x" * 900)) == 298
