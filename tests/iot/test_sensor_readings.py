"""Flood sensor nodes upload signed readings directly to the API."""

from __future__ import annotations

import hashlib
import hmac
import json
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

import app.main
from app.core.config import settings
from app.core.security import get_current_user
from app.services.base import get_myr_now
from app.services.iot import sensor_service  # noqa: F401  (patched by fake_db)
from tests.conftest import OFFICER_ID

KEY = "test-upload-key"
OFFICER = {"id": OFFICER_ID, "name": "Officer A", "role": "Disaster Management Officer", "agency": "NADMA"}
CITIZEN = {"id": "77777777-7777-4777-8777-777777777777", "name": "C", "role": "Citizen Reporter"}


@pytest.fixture()
def client(fake_db, monkeypatch):
    monkeypatch.setattr(settings, "IOT_UPLOAD_KEY", KEY)
    fake_db.tables["iot_nodes"] = []
    fake_db.tables["sensor_readings"] = []
    yield TestClient(app.main.app)
    app.main.app.dependency_overrides.clear()


def _batch(**kw):
    body = {
        "node_id": 1,
        "boot_id": 99,
        "uptime_s": 100,
        "readings": [
            {"seq": 1, "uptime_s": 40, "level_mm": 10, "status": 0},
            {"seq": 2, "uptime_s": 70, "level_mm": 45, "status": 2},
        ],
    }
    body.update(kw)
    return body


def _post(client, body, key=KEY):
    raw = json.dumps(body).encode()
    signature = hmac.new(key.encode(), raw, hashlib.sha256).hexdigest()
    return client.post("/api/v1/iot/readings", content=raw, headers={"X-Node-Signature": signature})


def test_a_signed_batch_is_stored_with_myr_times(client, fake_db):
    before = get_myr_now()
    r = _post(client, _batch())
    assert r.status_code == 200, r.text
    assert r.json() == {"accepted": 2}

    first, second = fake_db.tables["sensor_readings"]
    recorded = datetime.fromisoformat(first["recorded_at"])
    assert recorded.utcoffset() == timedelta(hours=8)
    assert timedelta(seconds=59) <= before - recorded <= timedelta(seconds=61)
    assert datetime.fromisoformat(second["recorded_at"]) - recorded == timedelta(seconds=30)

    [node] = fake_db.tables["iot_nodes"]
    assert node["last_level_mm"] == 45 and node["last_status"] == 2
    assert datetime.fromisoformat(node["last_seen_at"]).utcoffset() == timedelta(hours=8)


def test_a_retry_changes_nothing(client, fake_db):
    assert _post(client, _batch()).status_code == 200
    first_copy = list(fake_db.tables["sensor_readings"])
    assert _post(client, _batch(uptime_s=160)).status_code == 200
    assert fake_db.tables["sensor_readings"] == first_copy


def test_seq_restarting_after_a_reboot_is_a_new_reading(client, fake_db):
    assert _post(client, _batch()).status_code == 200
    assert _post(client, _batch(boot_id=100)).status_code == 200
    assert len(fake_db.tables["sensor_readings"]) == 4


def test_unsigned_or_forged_uploads_are_rejected(client, fake_db):
    assert client.post("/api/v1/iot/readings", json=_batch()).status_code == 401
    assert _post(client, _batch(), key="wrong").status_code == 401
    assert fake_db.tables["sensor_readings"] == []


def test_uploads_are_refused_until_a_key_is_set(client, monkeypatch):
    monkeypatch.setattr(settings, "IOT_UPLOAD_KEY", "")
    assert _post(client, _batch(), key="").status_code == 503


@pytest.mark.parametrize(
    "change",
    [
        {"readings": []},
        {"uptime_s": 50},  # a reading can't be newer than the upload
        {"readings": [{"seq": 1, "uptime_s": 1, "level_mm": 1, "status": 9}]},
        {"node_id": 70000},
    ],
)
def test_bad_batches_are_rejected(client, fake_db, change):
    assert _post(client, _batch(**change)).status_code == 422
    assert fake_db.tables["sensor_readings"] == []


def test_officers_read_newest_first_in_myr(client, fake_db):
    fake_db.tables["sensor_readings"] = [
        {"node_id": 1, "seq": 1, "level_mm": 10, "status": 0, "recorded_at": "2026-11-03T04:00:00+00:00"},
        {"node_id": 1, "seq": 2, "level_mm": 45, "status": 2, "recorded_at": "2026-11-03T04:00:30+00:00"},
        {"node_id": 2, "seq": 1, "level_mm": 5, "status": 0, "recorded_at": "2026-11-03T04:00:40+00:00"},
    ]
    app.main.app.dependency_overrides[get_current_user] = lambda: OFFICER
    r = client.get("/api/v1/iot/nodes/1/readings")
    assert r.status_code == 200, r.text
    assert [row["seq"] for row in r.json()] == [2, 1]
    assert r.json()[0]["recorded_at"] == "2026-11-03T12:00:30+08:00"


def test_officers_list_nodes_in_myr(client, fake_db):
    fake_db.tables["iot_nodes"] = [
        {"node_id": 2, "name": None, "last_seen_at": None, "last_level_mm": None, "last_status": None},
        {"node_id": 1, "name": "Demo", "last_seen_at": "2026-11-03T04:00:30+00:00", "last_level_mm": 45, "last_status": 2},
    ]
    app.main.app.dependency_overrides[get_current_user] = lambda: OFFICER
    r = client.get("/api/v1/iot/nodes")
    assert r.status_code == 200, r.text
    assert [row["node_id"] for row in r.json()] == [1, 2]
    assert r.json()[0]["last_seen_at"] == "2026-11-03T12:00:30+08:00"
    assert r.json()[1]["last_seen_at"] is None


def test_citizens_cannot_read_sensor_history(client):
    app.main.app.dependency_overrides[get_current_user] = lambda: CITIZEN
    assert client.get("/api/v1/iot/nodes/1/readings").status_code == 403
    assert client.get("/api/v1/iot/nodes").status_code == 403
