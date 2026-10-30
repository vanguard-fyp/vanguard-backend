"""Business contracts for citizen SOS ownership and notification isolation."""

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.core.security import get_current_user

OWNER = "77777777-7777-4777-8777-777777777777"
OTHER = "88888888-8888-4888-8888-888888888888"
REQUEST = "99999999-9999-4999-8999-999999999999"


@pytest.fixture
def audit_client(fake_db):
    fake_db.tables["assistance_requests"] = [{
        "id": REQUEST, "display_id": "SOS-2026-001", "request_type": "Rescue",
        "description": "Private rescue request", "location": "Test location",
        "lat": 6.12, "lng": 102.24, "people_affected": 1,
        "reporter_contact": "owner@example.invalid", "reported_by_user_id": OWNER,
        "status": "Pending", "priority": "High", "created_at": "2026-10-27T10:00:00+08:00",
    }]
    fake_db.tables["notifications"] = [{
        "id": "private-note", "user_id": OWNER, "title": "Private update",
        "message": "Owner only", "type": "info", "category": "System",
        "is_read": False, "created_at": "2026-10-27T10:00:00+08:00",
    }]
    app.dependency_overrides.clear()
    yield TestClient(app)
    app.dependency_overrides.clear()


def citizen(user_id):
    app.dependency_overrides[get_current_user] = lambda: {
        "id": user_id, "role": "Citizen Reporter", "name": "Test citizen",
    }


def test_sos_list_requires_sign_in(audit_client):
    response = audit_client.get("/api/v1/incidents/assistance-requests")
    assert response.status_code in (401, 403), response.text


@pytest.mark.parametrize("path", ["/users", "/missions", "/auth/me"])
def test_private_operations_never_use_a_development_officer(audit_client, path):
    assert audit_client.get("/api/v1" + path).status_code == 401


def test_sos_update_requires_sign_in(audit_client, fake_db):
    response = audit_client.patch(
        f"/api/v1/incidents/assistance-requests/{REQUEST}/status", json={"status": "Resolved"},
    )
    assert response.status_code in (401, 403), response.text
    assert fake_db.tables["assistance_requests"][0]["status"] == "Pending"


def test_citizen_cannot_read_another_sos(audit_client):
    citizen(OTHER)
    response = audit_client.get("/api/v1/incidents/assistance-requests")
    assert response.status_code in (401, 403) or response.json() == [], response.text


def test_citizen_cannot_cancel_another_sos(audit_client):
    citizen(OTHER)
    response = audit_client.patch(
        f"/api/v1/incidents/assistance-requests/{REQUEST}/status", json={"status": "Cancelled"},
    )
    assert response.status_code in (403, 404), response.text


def test_terminal_sos_cannot_return_to_pending(audit_client, fake_db):
    citizen(OWNER)
    fake_db.tables["assistance_requests"][0]["status"] = "Resolved"
    response = audit_client.patch(
        f"/api/v1/incidents/assistance-requests/{REQUEST}/status", json={"status": "Pending"},
    )
    assert response.status_code in (403, 409, 422), response.text


def test_notification_list_requires_sign_in(audit_client):
    response = audit_client.get("/api/v1/notifications")
    assert response.status_code in (401, 403), response.text


def test_notification_creation_requires_permission(audit_client):
    response = audit_client.post("/api/v1/notifications", json={
        "title": "Test", "message": "Test", "type": "info", "user_id": OWNER,
    })
    assert response.status_code in (401, 403), response.text


def test_citizen_cannot_read_another_notification(audit_client):
    citizen(OTHER)
    response = audit_client.get("/api/v1/notifications")
    assert response.status_code in (401, 403) or response.json() == [], response.text


def test_anonymous_cannot_mark_everyones_notifications_read(audit_client, fake_db):
    response = audit_client.post("/api/v1/notifications/read-all")
    assert response.status_code in (401, 403), response.text
    assert fake_db.tables["notifications"][0]["is_read"] is False


def test_owner_can_cancel_own_sos(audit_client):
    citizen(OWNER)
    response = audit_client.patch(
        f"/api/v1/incidents/assistance-requests/{REQUEST}/status", json={"status": "Cancelled"},
    )
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "Cancelled"
