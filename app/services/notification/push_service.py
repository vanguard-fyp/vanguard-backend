"""Citizen push notifications: the API queues, a separate worker sends.

The backend decides *what* to send and *where* (an announcement's targets, a
prediction's district) and writes one row to ``push_jobs``. It never loads
device tokens or calls FCM: that fan-out runs in ``cloud/push_worker``
(AWS Lambda, fed by an SQS queue), so it scales with the number of
citizens without loading the API.

How a job reaches the worker (``PUSH_DISPATCH_MODE``):

* ``off``    — queue only. Jobs stay ``queued``; the worker's sweep picks them up.
* ``http``   — POST ``{"job_id"}`` to ``PUSH_DISPATCH_URL``.
* ``sqs``    — send ``{"job_id"}`` to ``PUSH_SQS_QUEUE_URL`` (the worker Lambda reads it).

Queuing a push never blocks or fails the action that caused it.
"""

from __future__ import annotations

import json
import threading
from datetime import UTC, datetime, timedelta, timezone
from typing import Any

from fastapi import HTTPException

from app.core.config import settings
from app.core.logger import logger
from app.services.base import get_myr_now_iso, require_supabase

TABLE = "push_jobs"
TARGET_TYPES = ("State", "District", "Radius", "All")
KINDS = ("announcement", "prediction", "manual")
# Jobs the worker may still pick up; anything else is finished or being sent.
PENDING = ("queued", "dispatched", "dispatch_failed")
_TITLE_MAX, _BODY_MAX = 120, 480
_ADVISORY_NOTE = "AI prediction, advisory only — not an official order."
_OBSERVED_NOTE = "Automatic alert from JPS gauge readings, advisory only — not an official order."


def dispatch_mode() -> str:
    mode = (settings.PUSH_DISPATCH_MODE or "off").strip().lower()
    return mode if mode in ("off", "http", "sqs") else "off"


def status() -> dict[str, Any]:
    """Dispatch configuration for the console (no secrets)."""
    mode = dispatch_mode()
    configured = {"off": True, "http": bool(settings.PUSH_DISPATCH_URL),
                  "sqs": bool(settings.PUSH_SQS_QUEUE_URL)}[mode]
    return {"mode": mode, "configured": configured,
            "sends_now": mode != "off" and configured,
            "note": None if mode != "off" else "Jobs are queued until the push worker is deployed."}


def _clip(text: Any, limit: int) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def build_target(
    target_type: str,
    *,
    state: str | None = None,
    districts: list[str] | None = None,
    lat: float | None = None,
    lng: float | None = None,
    radius_km: float | None = None,
) -> dict[str, Any]:
    """Validated target the worker can match device tokens against."""
    if target_type not in TARGET_TYPES:
        raise ValueError(f"target type must be one of {TARGET_TYPES}")
    if target_type == "All":
        return {"type": "All"}
    if target_type == "Radius":
        if lat is None or lng is None or not radius_km or radius_km <= 0:
            raise ValueError("a radius target needs lat, lng and radius_km > 0")
        return {"type": "Radius", "lat": float(lat), "lng": float(lng), "radius_km": float(radius_km)}
    if not state:
        raise ValueError(f"a {target_type} target needs a state")
    if target_type == "State":
        return {"type": "State", "state": state}
    names = sorted({d for d in (districts or []) if d})
    if not names:
        raise ValueError("a District target needs at least one district")
    return {"type": "District", "state": state, "districts": names}


def enqueue(
    *,
    kind: str,
    title: str,
    body: str,
    target: dict[str, Any],
    dedupe_key: str,
    source_id: str | None = None,
    severity: str | None = None,
    is_advisory: bool = False,
    data: dict[str, Any] | None = None,
    created_by: str | None = None,
    expires_at: datetime | None = None,
) -> dict[str, Any] | None:
    """Queue one push job and hand it to the worker. Returns None when a job
    with the same ``dedupe_key`` already exists (nothing is sent twice)."""
    if kind not in KINDS:
        raise ValueError(f"kind must be one of {KINDS}")
    supabase = require_supabase()
    if supabase.table(TABLE).select("id").eq("dedupe_key", dedupe_key).limit(1).execute().data:
        return None
    now = datetime.now(UTC)
    # FCM data values must be strings.
    payload = {str(k): str(v) for k, v in {**(data or {}), "kind": kind, "advisory": str(is_advisory).lower()}.items()
               if v is not None}
    row = {
        "kind": kind, "source_id": source_id, "dedupe_key": dedupe_key,
        "title": _clip(title, _TITLE_MAX), "body": _clip(body, _BODY_MAX),
        "data": payload, "severity": severity, "is_advisory": is_advisory, "target": target,
        "status": "queued", "dispatch_attempts": 0, "created_by": created_by,
        "expires_at": (expires_at or now + timedelta(hours=24)).isoformat(),
        "created_at": now.isoformat(),
    }
    try:
        res = supabase.table(TABLE).insert(row).execute()
    except Exception as exc:  # noqa: BLE001
        if "duplicate" in str(exc).lower():
            return None
        raise
    job: dict[str, Any] = (res.data or [row])[0]
    logger.info("push job queued: %s (%s → %s)", job.get("id"), kind, target.get("type"))
    dispatch_async(job.get("id"))
    return job


def safe_enqueue(**kwargs: Any) -> dict[str, Any] | None:
    """:func:`enqueue` for side effects of other actions: logs, never raises."""
    try:
        return enqueue(**kwargs)
    except Exception as exc:  # noqa: BLE001 — a push must never fail the action
        logger.warning("push job not queued (%s): %s", kwargs.get("dedupe_key"), exc)
        return None


# ---------------------------------------------------------------------------
# Dispatch to the worker
# ---------------------------------------------------------------------------
def dispatch_async(job_id: Any) -> None:
    if job_id and dispatch_mode() != "off":
        threading.Thread(target=dispatch, args=(str(job_id),), name="push-dispatch", daemon=True).start()


def _post_http(job_id: str) -> None:
    import httpx

    url = settings.PUSH_DISPATCH_URL
    if not url:
        raise RuntimeError("PUSH_DISPATCH_URL is not set")
    headers = {"Content-Type": "application/json"}
    if settings.PUSH_DISPATCH_SECRET:
        headers["X-Push-Secret"] = settings.PUSH_DISPATCH_SECRET
    try:
        httpx.post(url, json={"job_id": job_id}, headers=headers,
                   timeout=settings.PUSH_DISPATCH_TIMEOUT_SECONDS).raise_for_status()
    except httpx.ReadTimeout:
        # The worker accepted the request and is still sending; it records the result.
        logger.info("push worker still sending job %s", job_id)


_sqs_client: Any = None


def _sqs() -> Any:
    """One boto3 SQS client per process. Credentials come from the standard
    AWS_ACCESS_KEY_ID / AWS_SECRET_ACCESS_KEY variables; the region is read
    from the queue URL (https://sqs.<region>.amazonaws.com/<account>/<name>)."""
    global _sqs_client
    if _sqs_client is None:
        import boto3
        from botocore.config import Config

        url = settings.PUSH_SQS_QUEUE_URL
        region = url.split("://", 1)[-1].split(".")[1] if url.count(".") >= 2 else None
        timeout = settings.PUSH_DISPATCH_TIMEOUT_SECONDS
        _sqs_client = boto3.client("sqs", region_name=region, config=Config(
            connect_timeout=timeout, read_timeout=timeout, retries={"max_attempts": 3}))
    return _sqs_client


def _send_sqs(job_id: str) -> None:
    url = settings.PUSH_SQS_QUEUE_URL
    if not url:
        raise RuntimeError("PUSH_SQS_QUEUE_URL is not set")
    _sqs().send_message(QueueUrl=url, MessageBody=json.dumps({"job_id": job_id}))


def dispatch(job_id: str) -> dict[str, Any]:
    """Hand a pending job to the worker and record the attempt. Never raises."""
    mode = dispatch_mode()
    if mode == "off":
        return {"job_id": job_id, "status": "queued", "dispatched": False}
    supabase = require_supabase()
    try:
        rows = supabase.table(TABLE).select("id, status, dispatch_attempts").eq("id", job_id).limit(1).execute().data
    except Exception as exc:  # noqa: BLE001
        logger.warning("push dispatch: job %s unreadable: %s", job_id, exc)
        return {"job_id": job_id, "status": "unknown", "dispatched": False}
    if not rows or rows[0].get("status") not in PENDING:
        return {"job_id": job_id, "status": rows[0].get("status") if rows else "missing", "dispatched": False}
    error: str | None = None
    try:
        _post_http(job_id) if mode == "http" else _send_sqs(job_id)
    except Exception as exc:  # noqa: BLE001
        error = _clip(exc, 300)
        logger.warning("push dispatch failed for %s: %s", job_id, error)
    new_status = "dispatch_failed" if error else "dispatched"
    try:
        # Only while still pending: a fast worker may already have finished the job.
        supabase.table(TABLE).update({
            "status": new_status, "last_error": error,
            "dispatch_attempts": int(rows[0].get("dispatch_attempts") or 0) + 1,
            "dispatched_at": get_myr_now_iso(),
        }).eq("id", job_id).in_("status", list(PENDING)).execute()
    except Exception as exc:  # noqa: BLE001
        logger.warning("push dispatch: could not record attempt for %s: %s", job_id, exc)
    return {"job_id": job_id, "status": new_status, "dispatched": error is None, "error": error}


# ---------------------------------------------------------------------------
# Officer controls
# ---------------------------------------------------------------------------
def list_jobs(limit: int = 50, kind: str | None = None) -> list[dict[str, Any]]:
    q = require_supabase().table(TABLE).select("*")
    if kind:
        q = q.eq("kind", kind)
    try:
        return q.order("created_at", desc=True).limit(limit).execute().data or []
    except Exception as exc:  # noqa: BLE001
        logger.error("push jobs unavailable: %s", exc)
        raise HTTPException(status_code=503, detail="Push jobs are unavailable (is the push_jobs migration applied?).") from exc


def _get(job_id: str) -> dict[str, Any]:
    rows = require_supabase().table(TABLE).select("*").eq("id", job_id).limit(1).execute().data
    if not rows:
        raise HTTPException(status_code=404, detail="Push job not found")
    job: dict[str, Any] = rows[0]
    return job


def retry(job_id: str) -> dict[str, Any]:
    """Send a failed or still-queued job to the worker again."""
    job = _get(job_id)
    if job.get("status") not in (*PENDING, "failed"):
        raise HTTPException(status_code=409, detail=f"A '{job.get('status')}' job cannot be retried.")
    if job.get("status") == "failed":
        require_supabase().table(TABLE).update({"status": "queued"}).eq("id", job_id).execute()
    if dispatch_mode() == "off":
        return {**_get(job_id), "dispatch": status()}
    return {**_get(job_id), "dispatch": dispatch(job_id)}


def cancel(job_id: str) -> dict[str, Any]:
    job = _get(job_id)
    if job.get("status") not in PENDING:
        raise HTTPException(status_code=409, detail=f"A '{job.get('status')}' job cannot be cancelled.")
    require_supabase().table(TABLE).update({"status": "cancelled"}).eq("id", job_id).in_("status", list(PENDING)).execute()
    return _get(job_id)


def create_manual(
    *, title: str, body: str, target: dict[str, Any], severity: str | None, user: dict[str, Any]
) -> dict[str, Any]:
    """An officer's direct push (e.g. a test to one district)."""
    now = datetime.now(UTC)
    job = enqueue(kind="manual", title=title, body=body, target=target, severity=severity,
                  dedupe_key=f"manual:{user.get('id')}:{now.isoformat()}", created_by=str(user.get("id")),
                  data={"type": "manual"})
    if job is None:
        raise HTTPException(status_code=409, detail="This push was already queued.")
    return {**job, "dispatch": status()}


# ---------------------------------------------------------------------------
# Triggers
# ---------------------------------------------------------------------------
def _parse_time(value: Any) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def announcement_target(ann: dict[str, Any]) -> dict[str, Any]:
    return build_target(
        str(ann.get("target_type") or "District"),
        state=ann.get("target_state"), districts=ann.get("target_districts"),
        lat=ann.get("lat"), lng=ann.get("lng"), radius_km=ann.get("radius_km"),
    )


def push_for_announcement(
    ann: dict[str, Any], *, update: bool = False, created_by: str | None = None
) -> dict[str, Any] | None:
    """Queue the citizen push for a published (or re-notified) announcement."""
    if not ann.get("id") or ann.get("active") is False:
        return None
    try:
        target = announcement_target(ann)
    except ValueError as exc:
        logger.warning("announcement %s not pushed: %s", ann.get("id"), exc)
        return None
    version = ann.get("updated_at") if update else "published"
    prefix = "Update: " if update else ""
    return safe_enqueue(
        kind="announcement", source_id=str(ann["id"]),
        dedupe_key=f"announcement:{ann['id']}:{version}",
        title=f"{prefix}{ann.get('category') or 'Alert'}: {ann.get('title') or ''}",
        body=ann.get("content") or "",
        target=target, severity=ann.get("severity"), created_by=created_by,
        expires_at=_parse_time(ann.get("expires_at")),
        data={"type": "announcement", "id": ann["id"], "category": ann.get("category"),
              "severity": ann.get("severity")},
    )


def push_for_prediction(pred: dict[str, Any]) -> dict[str, Any] | None:
    """Queue an AI early warning for citizens in the predicted district, once
    per prediction, when its score reaches the admin's push threshold."""
    from app.services.system.settings_service import setting

    minimum = int(setting("PUSH_PREDICTION_MIN_SCORE") or 0)
    score = pred.get("hazard_score")
    if not minimum or score is None or int(score) < minimum or pred.get("status", "active") != "active":
        return None
    state, district = pred.get("state"), pred.get("district")
    if not state or not district:
        return None
    hazard = pred.get("hazard_type") or "hazard"
    hours = pred.get("projected_within_hours")
    observed = (pred.get("signals") or {}).get("basis") == "observed"
    detail = pred.get("advisory") or (
        f"JPS gauges show {hazard.lower()} conditions now." if observed
        else f"Possible {hazard} within about {round(float(hours))} h." if hours is not None
        else f"Possible {hazard}."
    )
    window = float(hours) if hours is not None else 24.0
    # A prediction key ("flood:Kedah") lives for months, so "once" means once per
    # hazard and state per Malaysian day: later versions the same day add nothing.
    day = datetime.now(UTC).astimezone(timezone(timedelta(hours=8))).date().isoformat()
    return safe_enqueue(
        kind="prediction", source_id=str(pred.get("id") or pred.get("prediction_key")),
        dedupe_key=f"prediction:{pred.get('prediction_key')}:{day}",
        title=(f"Flood gauges alert: {hazard} conditions in {district}" if observed
               else f"AI early warning: possible {hazard} in {district}"),
        body=f"{_OBSERVED_NOTE if observed else _ADVISORY_NOTE} {detail} Follow official announcements.",
        target=build_target("District", state=state, districts=[district]),
        is_advisory=True,
        expires_at=datetime.now(UTC) + timedelta(hours=min(72.0, window + 12.0)),
        data={"type": "prediction", "id": pred.get("id"), "prediction_key": pred.get("prediction_key"),
              "hazard_type": hazard, "hazard_score": score, "confidence": pred.get("confidence")},
    )


def _covers(target: dict[str, Any], state: str | None, district: str | None, point: tuple[float, float] | None) -> bool:
    kind = target.get("type")
    if kind == "All":
        return True
    if kind == "Radius":
        if point is None:
            return False
        from app.services.geo.administrative_area_service import _haversine_km

        return _haversine_km(point[0], point[1], float(target["lat"]), float(target["lng"])) <= float(target["radius_km"])
    if not state or target.get("state") != state:
        return False
    return kind == "State" or district in (target.get("districts") or [])


def citizen_warnings(token: str | None = None, limit: int = 20) -> list[dict[str, Any]]:
    """AI early warnings pushed to this device's area that have not expired.

    Public (like announcements) so the citizen app can list what it was sent,
    also when a push was missed. Only the citizen-facing text is returned.
    """
    supabase = require_supabase()
    state = district = None
    point: tuple[float, float] | None = None
    if token:
        rows = (supabase.table("device_tokens").select("state, district, lat, lng").eq("token", token)
                .limit(1).execute().data) or []
        if rows:
            state, district = rows[0].get("state"), rows[0].get("district")
            if rows[0].get("lat") is not None and rows[0].get("lng") is not None:
                point = (float(rows[0]["lat"]), float(rows[0]["lng"]))
    if state is None and point is None:
        return []
    now = datetime.now(UTC)
    jobs = (
        supabase.table(TABLE).select("id, title, body, data, target, expires_at, created_at")
        .eq("kind", "prediction").neq("status", "cancelled").order("created_at", desc=True).limit(200).execute()
    ).data or []
    out: list[dict[str, Any]] = []
    for job in jobs:
        expires = _parse_time(job.get("expires_at"))
        if (expires and expires <= now) or not _covers(job.get("target") or {}, state, district, point):
            continue
        data = job.get("data") or {}
        out.append({"id": f"push:{job['id']}", "title": job["title"], "content": job["body"],
                    "category": "AI early warning", "severity": "", "is_advisory": True,
                    "hazard_type": data.get("hazard_type"), "created_at": job.get("created_at")})
        if len(out) >= limit:
            break
    return out


__all__ = [
    "build_target", "cancel", "citizen_warnings", "create_manual", "dispatch", "dispatch_mode", "enqueue", "list_jobs",
    "push_for_announcement", "push_for_prediction", "retry", "safe_enqueue", "status",
]
