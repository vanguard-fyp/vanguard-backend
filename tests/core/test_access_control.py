"""Operational data needs a sign-in; public safety information stays open."""

import pytest
from fastapi.testclient import TestClient

from app.core.security import get_current_user, get_sos_reporter
from app.main import app
from tests.conftest import INCIDENT_ID

OFFICER = {"id": "66666666-6666-4666-8666-666666666666", "role": "Disaster Management Officer", "name": "Officer A"}
CITIZEN = {"id": "77777777-7777-4777-8777-777777777777", "role": "Citizen Reporter", "name": "Citizen"}

LOCKED = [
    "/analytics/summary", "/analytics/kpi-trends", "/analytics/activity-feed", "/analytics/team-capacity",
    "/analytics/export/csv", "/analytics/export/pdf", "/analytics/export/excel", "/analytics/export/state-summary-csv",
    f"/incidents/{INCIDENT_ID}/logs", f"/incidents/{INCIDENT_ID}/sitrep-pdf", f"/incidents/{INCIDENT_ID}/sitrep-poster",
    "/warehouses/any-id",
]


@pytest.fixture
def client(fake_db):
    fake_db.tables["incidents"][0].update(reporter_name="Aisyah", reporter_contact="+60123456789",
                                          reported_by_user_id=CITIZEN["id"])
    fake_db.tables.setdefault("device_tokens", [])
    app.dependency_overrides.clear()
    yield TestClient(app)
    app.dependency_overrides.clear()


def signed_in(user):
    app.dependency_overrides[get_current_user] = lambda: user
    app.dependency_overrides[get_sos_reporter] = lambda: user


@pytest.mark.parametrize("path", LOCKED)
def test_operational_reads_need_a_sign_in(client, path):
    assert client.get(f"/api/v1{path}").status_code == 401


@pytest.mark.parametrize("path", LOCKED)
def test_citizens_cannot_read_operational_data(client, path):
    signed_in(CITIZEN)
    assert client.get(f"/api/v1{path}").status_code == 403


def test_facility_lookup_needs_a_sign_in(client):
    assert client.post("/api/v1/overpass/query?lat=3.1&lng=101.6").status_code == 401


@pytest.mark.parametrize("path", ["/incidents", "/announcements", "/incidents/affected-areas", "/incidents/administrative-areas"])
def test_public_safety_information_stays_open(client, path):
    assert client.get(f"/api/v1{path}").status_code == 200


def _reporter(client):
    listed = client.get("/api/v1/incidents").json()[0]
    single = client.get(f"/api/v1/incidents/{INCIDENT_ID}").json()
    return (listed.get("reporter_contact"), single.get("reporter_contact"), single.get("reporter_name"))


def test_reporter_details_are_hidden_from_the_public(client):
    assert _reporter(client) == (None, None, None)


def test_another_citizen_cannot_see_the_reporter(client):
    signed_in({**CITIZEN, "id": "88888888-8888-4888-8888-888888888888"})
    assert _reporter(client) == (None, None, None)


@pytest.mark.parametrize("viewer", [OFFICER, CITIZEN], ids=["officer", "the reporter"])
def test_officers_and_the_reporter_keep_the_details(client, viewer):
    signed_in(viewer)
    assert _reporter(client) == ("+60123456789", "+60123456789", "Aisyah")


def test_device_owner_comes_from_the_token_not_the_body(client, fake_db):
    forged = {"token": "fcm-1", "platform": "android", "user_id": OFFICER["id"]}
    assert client.post("/api/v1/notifications/register-device", json=forged).status_code == 201
    assert fake_db.tables["device_tokens"][-1]["user_id"] is None
    signed_in(CITIZEN)
    client.post("/api/v1/notifications/register-device", json={**forged, "token": "fcm-2"})
    assert fake_db.tables["device_tokens"][-1]["user_id"] == CITIZEN["id"]
