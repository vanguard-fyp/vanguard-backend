"""cloud/push_worker: targeting, batching, token clean-up and job status.

firebase_admin / functions_framework / supabase are stubbed: the worker has its
own requirements and is not installed into the backend .venv.
"""

from __future__ import annotations

import importlib.util
import pathlib
import sys
import types
from datetime import UTC, datetime, timedelta

import pytest

from tests.fakes import FakeSupabase

WORKER = pathlib.Path(__file__).resolve().parents[2] / "cloud" / "push_worker" / "main.py"


class UnregisteredError(Exception):
    pass


class SenderIdMismatchError(Exception):
    pass


class _Obj:
    def __init__(self, *args, **kwargs):
        self.args, self.__dict__["kw"] = args, kwargs
        self.__dict__.update(kwargs)


def _stub_modules(sent: list, dead: set) -> None:
    messaging = types.ModuleType("firebase_admin.messaging")
    for name in ("MulticastMessage", "Notification", "AndroidConfig", "AndroidNotification", "APNSConfig"):
        setattr(messaging, name, type(name, (_Obj,), {}))
    messaging.UnregisteredError, messaging.SenderIdMismatchError = UnregisteredError, SenderIdMismatchError

    def send_each_for_multicast(msg):
        sent.append(msg)
        responses = [types.SimpleNamespace(success=t not in dead, exception=None if t not in dead else UnregisteredError(t))
                     for t in msg.tokens]
        ok = sum(r.success for r in responses)
        return types.SimpleNamespace(responses=responses, success_count=ok, failure_count=len(responses) - ok)

    messaging.send_each_for_multicast = send_each_for_multicast
    fa = types.ModuleType("firebase_admin")
    fa._apps, fa.messaging = {"[DEFAULT]": object()}, messaging
    fa.initialize_app = lambda *a, **k: None
    ff = types.ModuleType("functions_framework")
    ff.http = ff.cloud_event = lambda fn: fn
    sb = types.ModuleType("supabase")
    sb.create_client = lambda *a: None
    sys.modules.update({"firebase_admin": fa, "firebase_admin.messaging": messaging,
                        "functions_framework": ff, "supabase": sb})


@pytest.fixture()
def worker(monkeypatch):
    saved = {k: sys.modules.get(k) for k in ("firebase_admin", "firebase_admin.messaging", "functions_framework", "supabase")}
    sent: list = []
    dead: set = {"dead-1"}
    _stub_modules(sent, dead)
    spec = importlib.util.spec_from_file_location("vanguard_push_worker", WORKER)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    db = FakeSupabase()
    db.tables["push_jobs"], db.tables["device_tokens"] = [], []
    mod._db = db
    yield types.SimpleNamespace(mod=mod, db=db, sent=sent)
    for k, v in saved.items():
        if v is None:
            sys.modules.pop(k, None)
        else:
            sys.modules[k] = v


def _job(db, **kw):
    job = {"id": f"job-{len(db.tables['push_jobs'])}", "title": "Evacuate", "body": "Move to PPS",
           "data": {"type": "announcement", "id": "a1"}, "status": "queued",
           "target": {"type": "District", "state": "Kelantan", "districts": ["Kota Bharu"]},
           "expires_at": (datetime.now(UTC) + timedelta(hours=6)).isoformat(),
           "created_at": datetime.now(UTC).isoformat()}
    job.update(kw)
    db.tables["push_jobs"].append(job)
    return job


def _tokens(db, n, state="Kelantan", district="Kota Bharu", **kw):
    start = len(db.tables["device_tokens"])
    for i in range(n):
        db.tables["device_tokens"].append({"id": f"d{start + i:05d}", "token": f"t{start + i}", "state": state,
                                           "district": district, "is_active": True, **kw})


def test_sends_only_to_the_target_area_in_fcm_sized_batches(worker):
    _tokens(worker.db, 1203)
    _tokens(worker.db, 5, district="Pasir Mas")
    worker.db.tables["device_tokens"].append({"id": "d99999", "token": "dead-1", "state": "Kelantan",
                                              "district": "Kota Bharu", "is_active": True})
    job = _job(worker.db)
    out = worker.mod.process(job["id"])
    assert out["status"] == "partial" and out["recipients"] == 1204
    assert out["success_count"] == 1203 and out["invalid_tokens"] == 1
    assert max(len(m.tokens) for m in worker.sent) <= 500
    assert all(m.data["job_id"] == job["id"] and m.android.notification.channel_id == "disaster_alerts"
               for m in worker.sent)
    dead = next(t for t in worker.db.tables["device_tokens"] if t["token"] == "dead-1")
    assert dead["is_active"] is False
    assert worker.db.tables["push_jobs"][0]["status"] == "partial"


def test_a_job_is_claimed_once(worker):
    _tokens(worker.db, 3)
    job = _job(worker.db)
    assert worker.mod.process(job["id"])["status"] == "sent"
    assert worker.mod.process(job["id"]) == {"job_id": job["id"], "skipped": "not pending"}
    assert len(worker.sent) == 1


def test_expired_and_empty_jobs(worker):
    old = _job(worker.db, expires_at=(datetime.now(UTC) - timedelta(minutes=1)).isoformat())
    assert worker.mod.process(old["id"])["status"] == "expired"
    empty = _job(worker.db, target={"type": "State", "state": "Sabah"})
    _tokens(worker.db, 2)
    assert worker.mod.process(empty["id"])["status"] == "no_recipients"
    assert worker.sent == []


def test_radius_target_uses_distance(worker):
    worker.db.tables["device_tokens"] += [
        {"id": "r1", "token": "near", "lat": 6.13, "lng": 102.25, "is_active": True},
        {"id": "r2", "token": "far", "lat": 6.40, "lng": 102.25, "is_active": True},  # ~30 km north
    ]
    job = _job(worker.db, target={"type": "Radius", "lat": 6.12, "lng": 102.24, "radius_km": 10})
    assert worker.mod.process(job["id"])["recipients"] == 1
    assert worker.sent[0].tokens == ["near"]


def test_sweep_and_http_auth(worker, monkeypatch):
    _tokens(worker.db, 1)
    _job(worker.db)
    _job(worker.db, status="sent")
    monkeypatch.setenv("PUSH_WORKER_SECRET", "s3cret")

    class Req:
        def __init__(self, headers, body):
            self.headers, self.body = headers, body

        def get_json(self, silent=False):
            return self.body

    assert worker.mod.push_http(Req({}, {"sweep": True}))[1] == 403
    out = worker.mod.push_http(Req({"X-Push-Secret": "s3cret"}, {"sweep": True}))
    assert [p["status"] for p in out["processed"]] == ["sent"]


def test_lambda_handler_sqs_batch_and_sweep(worker, monkeypatch):
    """lambda_function: one bad SQS record is retried alone; sweep sends pending jobs."""
    monkeypatch.setitem(sys.modules, "main", worker.mod)
    for var in ("SSM_SUPABASE_SERVICE_ROLE_KEY", "SSM_FIREBASE_SERVICE_ACCOUNT"):
        monkeypatch.delenv(var, raising=False)
    spec = importlib.util.spec_from_file_location("vanguard_push_lambda", WORKER.parent / "lambda_function.py")
    handler_mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(handler_mod)

    _tokens(worker.db, 2)
    good = _job(worker.db)
    event = {"Records": [
        {"messageId": "m-good", "body": f'{{"job_id": "{good["id"]}"}}'},
        {"messageId": "m-bad", "body": "not json"},
    ]}
    assert handler_mod.handler(event) == {"batchItemFailures": [{"itemIdentifier": "m-bad"}]}
    assert good["status"] == "sent" and len(worker.sent) == 1

    later = _job(worker.db)
    assert [p["job_id"] for p in handler_mod.handler({"sweep": True})["processed"]] == [later["id"]]
    # Redelivered message for a finished job: claimed already, nothing is re-sent.
    assert handler_mod.handler({"Records": [{"messageId": "m-again", "body": f'{{"job_id": "{good["id"]}"}}'}]}) \
        == {"batchItemFailures": []}
    assert len(worker.sent) == 2
