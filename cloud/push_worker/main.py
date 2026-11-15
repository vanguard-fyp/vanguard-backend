"""Vanguard push worker: sends queued ``push_jobs`` to citizens' phones via FCM.

Runs outside the API so the fan-out scales with the number of citizens. The
API decides what to send and where; this worker only resolves the target to
device tokens, sends, and records the result.

Entry points:

* Production: AWS Lambda, ``lambda_function.handler`` (SQS messages
  ``{"job_id": "..."}`` and a scheduled ``{"sweep": true}``).
* Local: ``push_http`` under the Functions Framework. ``{"job_id": "..."}``
  sends one job; ``{"sweep": true}`` sends every pending job.

Environment:

* ``SUPABASE_URL``, ``SUPABASE_SERVICE_ROLE_KEY``
* ``FIREBASE_SERVICE_ACCOUNT_JSON`` — the Firebase service-account key as JSON
  text (Lambda loads it from SSM). Locally ``GOOGLE_APPLICATION_CREDENTIALS``
  (a path to the same key file) works too.
* ``PUSH_WORKER_SECRET`` — optional; when set, HTTP calls must send it as ``X-Push-Secret``
"""

from __future__ import annotations

import hmac
import json
import math
import os
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import firebase_admin
from firebase_admin import messaging
from supabase import create_client

try:  # only needed to run push_http locally; not installed on Lambda
    import functions_framework
except ImportError:  # pragma: no cover
    functions_framework = None

JOBS, TOKENS = "push_jobs", "device_tokens"
PENDING = ["queued", "dispatched", "dispatch_failed"]
FCM_BATCH = 500   # FCM multicast limit
PAGE = 1000       # tokens read per query
SWEEP_LIMIT = 25  # jobs per sweep call
ANDROID_CHANNEL = "disaster_alerts"  # created by the mobile app
ANDROID_ICON = "ic_stat_vanguard"  # white Vanguard logo bundled in the app
ANDROID_COLOR = "#1565D8"

_db: Any = None


def _supabase() -> Any:
    global _db
    if _db is None:
        _db = create_client(os.environ["SUPABASE_URL"], os.environ["SUPABASE_SERVICE_ROLE_KEY"])
    return _db


def _firebase() -> None:
    if firebase_admin._apps:
        return
    raw = os.environ.get("FIREBASE_SERVICE_ACCOUNT_JSON", "").strip()
    if raw:
        from firebase_admin import credentials

        firebase_admin.initialize_app(credentials.Certificate(json.loads(raw)))
    else:  # GOOGLE_APPLICATION_CREDENTIALS / Google default credentials
        firebase_admin.initialize_app()


def _now() -> datetime:
    return datetime.now(UTC)


def _parse(value: Any) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def _km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = (math.sin((p2 - p1) / 2) ** 2
         + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lng2 - lng1) / 2) ** 2)
    return 2 * 6371.0 * math.asin(math.sqrt(a))


def _token_pages(target: dict[str, Any]) -> Iterator[list[str]]:
    """Active device tokens in the target area, a page at a time."""
    kind = target.get("type")
    if kind not in ("State", "District", "Radius", "All"):
        raise ValueError(f"unknown target type {kind!r}")
    offset = 0
    while True:
        q = _supabase().table(TOKENS).select("id, token, lat, lng").eq("is_active", True)
        if kind == "State":
            q = q.eq("state", target["state"])
        elif kind == "District":
            q = q.eq("state", target["state"]).in_("district", target["districts"])
        elif kind == "Radius":
            lat, lng, r = float(target["lat"]), float(target["lng"]), float(target["radius_km"])
            dlat, dlng = r / 111.0, r / (111.0 * max(math.cos(math.radians(lat)), 0.01))
            q = q.gte("lat", lat - dlat).lte("lat", lat + dlat).gte("lng", lng - dlng).lte("lng", lng + dlng)
        rows = q.order("id").range(offset, offset + PAGE - 1).execute().data or []
        if kind == "Radius":
            yield [row["token"] for row in rows if row.get("lat") is not None and row.get("lng") is not None
                   and _km(lat, lng, float(row["lat"]), float(row["lng"])) <= r]
        else:
            yield [row["token"] for row in rows]
        if len(rows) < PAGE:
            return
        offset += PAGE


def _message(job: dict[str, Any], tokens: list[str]) -> messaging.MulticastMessage:
    data = {str(k): str(v) for k, v in (job.get("data") or {}).items() if v is not None}
    data["job_id"] = str(job["id"])
    expires = _parse(job.get("expires_at"))
    ttl = max(expires - _now(), timedelta(minutes=5)) if expires else timedelta(hours=24)
    return messaging.MulticastMessage(
        tokens=tokens,
        notification=messaging.Notification(title=job["title"], body=job["body"]),
        data=data,
        android=messaging.AndroidConfig(
            priority="high", ttl=ttl,
            notification=messaging.AndroidNotification(
                channel_id=ANDROID_CHANNEL, icon=ANDROID_ICON, color=ANDROID_COLOR,
            ),
        ),
        apns=messaging.APNSConfig(headers={"apns-priority": "10"}),
    )


def _finish(job_id: str, **fields: Any) -> dict[str, Any]:
    fields["completed_at"] = _now().isoformat()
    _supabase().table(JOBS).update(fields).eq("id", job_id).execute()
    return {"job_id": job_id, **fields}


def process(job_id: str) -> dict[str, Any]:
    """Send one job. Safe to call twice: only a pending job is claimed."""
    db = _supabase()
    claimed = (
        db.table(JOBS).update({"status": "sending", "started_at": _now().isoformat()})
        .eq("id", job_id).in_("status", PENDING).execute()
    ).data or []
    if not claimed:
        return {"job_id": job_id, "skipped": "not pending"}
    job = claimed[0]
    expires = _parse(job.get("expires_at"))
    if expires and expires <= _now():
        return _finish(job_id, status="expired", recipients=0)

    total = sent = failed = 0
    dead: list[str] = []
    errors: list[str] = []
    try:
        _firebase()
        for page in _token_pages(job.get("target") or {}):
            for i in range(0, len(page), FCM_BATCH):
                chunk = page[i:i + FCM_BATCH]
                result = messaging.send_each_for_multicast(_message(job, chunk))
                total += len(chunk)
                sent += result.success_count
                failed += result.failure_count
                for token, resp in zip(chunk, result.responses):
                    if resp.success:
                        continue
                    # Only "this token is gone" errors retire a token; anything
                    # else (quota, bad payload) leaves it active.
                    if isinstance(resp.exception, (messaging.UnregisteredError, messaging.SenderIdMismatchError)):
                        dead.append(token)
                    elif len(errors) < 3:
                        errors.append(str(resp.exception)[:200])
    except Exception as exc:  # noqa: BLE001 — record the failure on the job
        return _finish(job_id, status="partial" if sent else "failed", recipients=total, success_count=sent,
                       failure_count=failed, invalid_tokens=len(dead), last_error=str(exc)[:300])
    finally:
        # After paging (deactivating mid-way would shift the pages).
        for i in range(0, len(dead), 200):
            db.table(TOKENS).update({"is_active": False}).in_("token", dead[i:i + 200]).execute()

    status = ("no_recipients" if total == 0 else "sent" if failed == 0
              else "failed" if sent == 0 else "partial")
    return _finish(job_id, status=status, recipients=total, success_count=sent, failure_count=failed,
                   invalid_tokens=len(dead), last_error="; ".join(errors) or None)


def sweep(limit: int = SWEEP_LIMIT) -> dict[str, Any]:
    """Send pending jobs, oldest first."""
    rows = (
        _supabase().table(JOBS).select("id").in_("status", PENDING)
        .order("created_at").limit(limit).execute()
    ).data or []
    return {"processed": [process(str(r["id"])) for r in rows]}


def _authorised(headers: Any) -> bool:
    secret = os.environ.get("PUSH_WORKER_SECRET", "")
    return not secret or hmac.compare_digest(headers.get("X-Push-Secret", ""), secret)


def _http_trigger(fn: Any) -> Any:
    return functions_framework.http(fn) if functions_framework else fn


@_http_trigger
def push_http(request: Any) -> Any:
    if not _authorised(request.headers):
        return {"error": "forbidden"}, 403
    body = request.get_json(silent=True) or {}
    if body.get("sweep"):
        return sweep()
    if not body.get("job_id"):
        return {"error": "job_id or sweep is required"}, 400
    return process(str(body["job_id"]))

