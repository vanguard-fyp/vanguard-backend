"""An SOS relayed by a flood sensor reaches officers as one ordinary SOS."""

from __future__ import annotations

import hashlib
import hmac
import json
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

import app.main
from app.core.config import settings
from app.models.incident import AssistanceRequestCreate
from app.services.base import get_myr_now
from app.services.iot import sensor_service  # noqa: F401  (patched by fake_db)
from app.services.mobile import assistance_service
from app.services.mobile.assistance_service import create_assistance_request
from tests.conftest import OFFICER_ID

KEY = "test-upload-key"
REQUEST_ID = "aaaaaaaa-1111-4111-8111-aaaaaaaaaaaa"
CITIZEN = {"id": "77777777-7777-4777-8777-777777777777", "name": "C", "role": "Citizen Reporter"}


@pytest.fixture()
def client(fake_db, monkeypatch):
    monkeypatch.setattr(settings, "IOT_UPLOAD_KEY", KEY)
    fake_db.tables["assistance_requests"] = []
    return TestClient(app.main.app)


def _sos(**extra):
    body = {
        "client_request_id": REQUEST_ID,
        "request_type": "Rescue",
        "description": "Trapped on roof",
        "location": "Kg Sireh",
        "lat": 6.12,
        "lng": 102.24,
        "people_affected": 3,
        "reporter_contact": "0123456789",
    }
    body.update(extra)
    return body


def _post(client, request, key=KEY):
    raw = json.dumps({"node_id": 1, "request": request}).encode()
    signature = hmac.new(key.encode(), raw, hashlib.sha256).hexdigest()
    return client.post("/api/v1/iot/sos", content=raw, headers={"X-Node-Signature": signature})


def test_a_relayed_sos_becomes_a_pending_request_with_a_reference(client, fake_db):
    asked = get_myr_now() - timedelta(minutes=5)
    r = _post(client, _sos(requested_at=asked.isoformat()))
    assert r.status_code == 200, r.text

    [row] = fake_db.tables["assistance_requests"]
    assert r.json()["reference"] == row["display_id"]
    assert row["status"] == "Pending" and row["priority"] == "High"
    assert row["lat"] == 6.12 and row["lng"] == 102.24
    assert row["reporter_contact"] == "0123456789"
    assert row["reported_by_user_id"] is None
    assert row["created_at"] == asked.isoformat()


def test_a_retry_returns_the_same_reference(client, fake_db):
    first = _post(client, _sos())
    second = _post(client, _sos())
    assert second.status_code == 200
    assert second.json()["reference"] == first.json()["reference"]
    assert len(fake_db.tables["assistance_requests"]) == 1


def test_the_phones_own_copy_doesnt_duplicate_and_links_the_account(client, fake_db):
    relayed = _post(client, _sos()).json()["reference"]
    later = create_assistance_request(AssistanceRequestCreate(**_sos()), current_user=CITIZEN)
    assert later["display_id"] == relayed
    [row] = fake_db.tables["assistance_requests"]
    assert row["reported_by_user_id"] == CITIZEN["id"]


def test_an_existing_owner_is_never_replaced(fake_db):
    fake_db.tables["assistance_requests"] = []
    create_assistance_request(AssistanceRequestCreate(**_sos()), current_user=CITIZEN)
    other = {**CITIZEN, "id": OFFICER_ID}
    create_assistance_request(AssistanceRequestCreate(**_sos()), current_user=other)
    [row] = fake_db.tables["assistance_requests"]
    assert row["reported_by_user_id"] == CITIZEN["id"]


def test_two_routes_racing_still_make_one_sos(fake_db, monkeypatch):
    fake_db.tables["assistance_requests"] = []
    create_assistance_request(AssistanceRequestCreate(**_sos()))
    real_find = assistance_service._find_by_client_request_id
    misses = iter([None])  # the other route inserts just after this check
    monkeypatch.setattr(
        assistance_service,
        "_find_by_client_request_id",
        lambda *args: next(misses, real_find(*args)),
    )
    original_table = fake_db.table

    def table(name):
        query = original_table(name)

        def insert(_payload):
            raise RuntimeError("duplicate key value violates unique constraint")

        query.insert = insert
        return query

    monkeypatch.setattr(fake_db, "table", table)
    row = create_assistance_request(AssistanceRequestCreate(**_sos()))
    assert row["client_request_id"] == REQUEST_ID
    assert len(fake_db.tables["assistance_requests"]) == 1


def test_unsigned_or_forged_relays_are_rejected(client, fake_db):
    assert client.post("/api/v1/iot/sos", json={"node_id": 1, "request": _sos()}).status_code == 401
    assert _post(client, _sos(), key="wrong").status_code == 401
    assert fake_db.tables["assistance_requests"] == []


@pytest.mark.parametrize(
    "change",
    [{"lat": 123.0}, {"description": ""}, {"client_request_id": "not-a-uuid"}, {"client_request_id": None}],
)
def test_bad_relays_are_rejected(client, fake_db, change):
    assert _post(client, _sos(**change)).status_code == 422
    assert fake_db.tables["assistance_requests"] == []
