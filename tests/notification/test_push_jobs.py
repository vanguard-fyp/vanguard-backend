"""Citizen push base: the API queues push_jobs; it never loads tokens or calls FCM."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import app.main
from app.core.config import settings
from app.core.security import get_current_user
from app.services.intelligence import prediction_service
from app.services.notification import push_service
from tests.conftest import OFFICER_ID

OFFICER = {"id": OFFICER_ID, "name": "Officer A", "role": "Disaster Management Officer", "agency": "NADMA"}
CITIZEN = {"id": "77777777-7777-4777-8777-777777777777", "name": "C", "role": "Citizen Reporter"}


@pytest.fixture()
def as_user(fake_db):
    fake_db.tables["announcements"] = []
    fake_db.tables["push_jobs"] = []
    fake_db.tables["device_tokens"] = []

    def set_user(user):
        app.main.app.dependency_overrides[get_current_user] = lambda: user
        return TestClient(app.main.app)

    yield set_user
    app.main.app.dependency_overrides.clear()


def _ann(**kw):
    body = {"title": "Evacuate now", "category": "Evacuation Order", "target_type": "District",
            "target_state": "kelantan", "target_districts": ["kota bharu"], "severity": "High",
            "content": "Move to PPS SK Kota Bharu."}
    body.update(kw)
    return body


def test_publishing_an_announcement_queues_one_push_for_its_area(fake_db, as_user):
    r = as_user(OFFICER).post("/api/v1/announcements", json=_ann())
    assert r.status_code == 201, r.text
    assert r.json()["push_job"]["status"] == "queued" and r.json()["push_job"]["mode"] == "off"
    [job] = fake_db.tables["push_jobs"]
    assert job["kind"] == "announcement" and job["status"] == "queued"
    assert job["target"] == {"type": "District", "state": "Kelantan", "districts": ["Kota Bharu"]}
    assert job["title"] == "Evacuation Order: Evacuate now" and job["created_by"] == OFFICER_ID
    assert job["data"]["type"] == "announcement" and job["data"]["advisory"] == "false"
    assert all(isinstance(v, str) for v in job["data"].values())  # FCM data must be strings
    assert "notify_citizens" not in fake_db.tables["announcements"][0]  # not a DB column


def test_publish_without_push_and_edits_do_not_spam(fake_db, as_user):
    client = as_user(OFFICER)
    ann = client.post("/api/v1/announcements", json=_ann(notify_citizens=False)).json()
    assert fake_db.tables["push_jobs"] == []
    client.patch(f"/api/v1/announcements/{ann['id']}", json={"content": "Typo fixed"})
    assert fake_db.tables["push_jobs"] == []


def test_resend_as_update_queues_a_new_version(fake_db, as_user):
    client = as_user(OFFICER)
    ann = client.post("/api/v1/announcements", json=_ann()).json()
    r = client.patch(f"/api/v1/announcements/{ann['id']}", json={"notify_citizens": True})
    assert r.status_code == 200, r.text
    jobs = fake_db.tables["push_jobs"]
    assert len(jobs) == 2 and jobs[1]["title"].startswith("Update: ")
    assert len({j["dedupe_key"] for j in jobs}) == 2


def test_withdrawn_announcement_is_not_pushed(fake_db, as_user):
    client = as_user(OFFICER)
    ann = client.post("/api/v1/announcements", json=_ann(notify_citizens=False)).json()
    client.patch(f"/api/v1/announcements/{ann['id']}", json={"active": False, "notify_citizens": True})
    assert fake_db.tables["push_jobs"] == []


def test_push_failure_never_fails_publishing(fake_db, as_user, monkeypatch):
    monkeypatch.setattr(push_service, "enqueue", lambda **_: (_ for _ in ()).throw(RuntimeError("db down")))
    r = as_user(OFFICER).post("/api/v1/announcements", json=_ann())
    assert r.status_code == 201 and r.json()["push_job"] is None


def _prediction(**kw):
    row = {"id": "p1", "prediction_key": "forecast:flood:0302", "hazard_type": "Flood", "state": "Kelantan",
           "district": "Kota Bharu", "hazard_score": 85, "confidence": 70, "projected_within_hours": 18,
           "advisory": "River levels are forecast to rise.", "status": "active"}
    row.update(kw)
    return row


def test_strong_prediction_is_pushed_once_and_marked_advisory(fake_db):
    fake_db.tables["push_jobs"] = []
    job = push_service.push_for_prediction(_prediction())
    assert job is not None and job["is_advisory"] is True
    assert job["title"] == "AI early warning: possible Flood in Kota Bharu"
    assert "advisory only" in job["body"] and "not an official order" in job["body"]
    assert job["target"] == {"type": "District", "state": "Kelantan", "districts": ["Kota Bharu"]}
    # A later version of the same prediction is not pushed again.
    assert push_service.push_for_prediction(_prediction(id="p2", hazard_score=95)) is None
    assert len(fake_db.tables["push_jobs"]) == 1


def test_prediction_below_threshold_or_switched_off_is_not_pushed(fake_db, monkeypatch):
    fake_db.tables["push_jobs"] = []
    assert push_service.push_for_prediction(_prediction(hazard_score=79)) is None  # default threshold 80
    from app.services.system import settings_service

    monkeypatch.setattr(settings_service, "setting",
                        lambda key: 0 if key == "PUSH_PREDICTION_MIN_SCORE" else None)
    assert push_service.push_for_prediction(_prediction(hazard_score=99)) is None
    assert fake_db.tables["push_jobs"] == []


def test_scan_queues_push_for_new_predictions(fake_db, monkeypatch):
    fake_db.tables["push_jobs"], fake_db.tables["hazard_predictions"] = [], []
    cand = {k: v for k, v in _prediction().items() if k not in ("id", "advisory", "status")}
    cand.update(signals={}, exposed_population=1000, lat=6.1, lng=102.2)
    monkeypatch.setattr(prediction_service, "compute_all_candidates",
                        lambda: ([cand], {"gdacs": True, "forecast": True, "air_quality": True}))
    assert prediction_service.run_scan(with_advisory=False)["written"] == 1
    assert prediction_service.run_scan(with_advisory=False)["unchanged"] == 1
    [job] = fake_db.tables["push_jobs"]
    assert job["kind"] == "prediction" and job["source_id"] == fake_db.tables["hazard_predictions"][0]["id"]


def test_http_dispatch_posts_job_id_and_records_attempt(fake_db, monkeypatch):
    fake_db.tables["push_jobs"] = []
    monkeypatch.setattr(settings, "PUSH_DISPATCH_MODE", "off")
    job = push_service.enqueue(kind="manual", title="Test push", body="Hello", dedupe_key="t1",
                               target={"type": "All"})
    assert job is not None
    calls = []

    class Resp:
        def raise_for_status(self):
            return None

    import httpx

    monkeypatch.setattr(httpx, "post", lambda url, **kw: calls.append((url, kw)) or Resp())
    monkeypatch.setattr(settings, "PUSH_DISPATCH_MODE", "http")
    monkeypatch.setattr(settings, "PUSH_DISPATCH_URL", "http://worker.test/push")
    monkeypatch.setattr(settings, "PUSH_DISPATCH_SECRET", "s3cret")
    out = push_service.dispatch(job["id"])
    assert out["dispatched"] is True
    url, kw = calls[0]
    assert url == "http://worker.test/push" and kw["json"] == {"job_id": job["id"]}
    assert kw["headers"]["X-Push-Secret"] == "s3cret"
    row = fake_db.tables["push_jobs"][0]
    assert row["status"] == "dispatched" and row["dispatch_attempts"] == 1


def test_sqs_dispatch_sends_job_id_to_the_queue(fake_db, monkeypatch):
    fake_db.tables["push_jobs"] = []
    monkeypatch.setattr(settings, "PUSH_DISPATCH_MODE", "off")
    job = push_service.enqueue(kind="manual", title="Test push", body="Hello", dedupe_key="t-sqs",
                               target={"type": "All"})
    sent = []

    class FakeSqs:
        def send_message(self, **kw):
            sent.append(kw)
            return {"MessageId": "m-1"}

    queue = "https://sqs.ap-southeast-1.amazonaws.com/123456789012/vanguard-push"
    monkeypatch.setattr(push_service, "_sqs", lambda: FakeSqs())
    monkeypatch.setattr(settings, "PUSH_DISPATCH_MODE", "sqs")
    monkeypatch.setattr(settings, "PUSH_SQS_QUEUE_URL", queue)
    assert push_service.status()["sends_now"] is True
    out = push_service.dispatch(job["id"])
    assert out["dispatched"] is True
    assert sent == [{"QueueUrl": queue, "MessageBody": f'{{"job_id": "{job["id"]}"}}'}]
    assert fake_db.tables["push_jobs"][0]["status"] == "dispatched"


def test_sqs_mode_without_queue_url_is_not_configured(monkeypatch):
    monkeypatch.setattr(settings, "PUSH_DISPATCH_MODE", "sqs")
    monkeypatch.setattr(settings, "PUSH_SQS_QUEUE_URL", "")
    assert push_service.status() == {"mode": "sqs", "configured": False, "sends_now": False, "note": None}


def test_failed_dispatch_is_recorded_and_retryable(fake_db, monkeypatch):
    fake_db.tables["push_jobs"] = []
    job = push_service.enqueue(kind="manual", title="Test push", body="Hello", dedupe_key="t2",
                               target={"type": "All"})
    import httpx

    def boom(url, **kw):
        raise httpx.ConnectError("refused")

    monkeypatch.setattr(httpx, "post", boom)
    monkeypatch.setattr(settings, "PUSH_DISPATCH_MODE", "http")
    monkeypatch.setattr(settings, "PUSH_DISPATCH_URL", "http://worker.test/push")
    assert push_service.dispatch(job["id"])["dispatched"] is False
    row = fake_db.tables["push_jobs"][0]
    assert row["status"] == "dispatch_failed" and "refused" in row["last_error"]
    # A job the worker already finished is not re-dispatched.
    row["status"] = "sent"
    assert push_service.dispatch(job["id"])["dispatched"] is False


def test_manual_push_endpoint_validates_and_requires_permission(fake_db, as_user):
    body = {"title": "Drill", "body": "This is a test alert.", "target": {"type": "District", "state": "Kelantan",
                                                                       "districts": ["Kota Bharu"]}}
    assert as_user(CITIZEN).post("/api/v1/notifications/push-jobs", json=body).status_code == 403
    bad = {**body, "target": {"type": "District", "state": "Kelantan", "districts": ["Petaling"]}}
    assert as_user(OFFICER).post("/api/v1/notifications/push-jobs", json=bad).status_code == 422
    r = as_user(OFFICER).post("/api/v1/notifications/push-jobs", json=body)
    assert r.status_code == 201, r.text
    assert r.json()["kind"] == "manual" and r.json()["dispatch"]["mode"] == "off"
    jobs = as_user(OFFICER).get("/api/v1/notifications/push-jobs").json()
    assert [j["id"] for j in jobs] == [r.json()["id"]]
    cancelled = as_user(OFFICER).post(f"/api/v1/notifications/push-jobs/{r.json()['id']}/cancel").json()
    assert cancelled["status"] == "cancelled"
    assert as_user(OFFICER).post(f"/api/v1/notifications/push-jobs/{r.json()['id']}/retry").status_code == 409


def test_device_registration_stores_canonical_area(fake_db, as_user):
    client = as_user(CITIZEN)
    r = client.post("/api/v1/notifications/register-device",
                    json={"token": "tok-1", "lat": 6.125, "lng": 102.238})
    assert r.status_code == 201, r.text
    row = fake_db.tables["device_tokens"][0]
    assert (row["state"], row["district"]) == ("Kelantan", "Kota Bharu") and row["administrative_area_id"]
    # Re-registering without location keeps the last known area.
    client.post("/api/v1/notifications/register-device", json={"token": "tok-1"})
    assert fake_db.tables["device_tokens"][0]["district"] == "Kota Bharu"
    client.post("/api/v1/notifications/register-device", json={"token": "tok-1", "clear_location": True})
    assert fake_db.tables["device_tokens"][0]["district"] is None
    client.post("/api/v1/notifications/unregister-device", json={"token": "tok-1"})
    assert fake_db.tables["device_tokens"][0]["is_active"] is False


def test_device_registration_by_state_name(fake_db, as_user):
    r = as_user(CITIZEN).post("/api/v1/notifications/register-device",
                              json={"token": "tok-2", "state": "KELANTAN", "district": "kota bharu"})
    assert r.status_code == 201
    assert fake_db.tables["device_tokens"][0]["district"] == "Kota Bharu"
    bad = as_user(CITIZEN).post("/api/v1/notifications/register-device", json={"token": "tok-3", "state": "Atlantis"})
    assert bad.status_code == 422


def test_citizen_warnings_only_for_the_devices_area(fake_db, as_user):
    client = as_user(CITIZEN)
    client.post("/api/v1/notifications/register-device", json={"token": "tok-kb", "lat": 6.125, "lng": 102.238})
    push_service.push_for_prediction(_prediction())
    push_service.push_for_prediction(_prediction(prediction_key="forecast:flood:0000", district="Pasir Mas"))
    out = client.post("/api/v1/notifications/warnings", json={"token": "tok-kb"}).json()
    assert [w["title"] for w in out] == ["AI early warning: possible Flood in Kota Bharu"]
    assert out[0]["is_advisory"] is True and out[0]["id"].startswith("push:")
    # Unknown device, or no area stored: nothing (never a guess).
    assert client.post("/api/v1/notifications/warnings", json={"token": "other"}).json() == []
