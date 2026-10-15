"""Persistence for ``incident_assessments`` (idempotent run bookkeeping).

Concurrency/idempotency rules (backed by DB indexes from migration
20261010_ai_pipeline_dispatch_media.sql):

* At most one ``queued``/``processing`` row per incident
  (``uq_assessment_one_active_per_incident``). A second start request returns
  the active run instead of creating another — so duplicate submissions,
  retries and double-clicks never run the pipeline twice in parallel.
* A client ``idempotency_key`` maps to exactly one run per incident.
* A run stuck in ``queued``/``processing`` longer than
  :data:`STALE_RUN_MINUTES` is marked ``failed`` before a new run starts, so a
  crashed worker cannot block reassessment forever.
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import HTTPException

from app.core.logger import logger
from app.services.intelligence.contract import IncidentAssessment
from app.services.system.settings_service import setting

TABLE = "incident_assessments"
ACTIVE_STATUSES = ("queued", "processing")
USABLE_STATUSES = ("completed", "partial", "insufficient_evidence")
STALE_RUN_MINUTES = 15
# A usable assessment older than this is shown as stale (re-assessment advised).
STALE_ASSESSMENT_HOURS = 6  # default; runtime value: setting("STALE_ASSESSMENT_HOURS")

_FINGERPRINT_FIELDS = (
    "type", "severity", "lat", "lng", "state", "district", "affected_population",
    "casualties_count", "infrastructure_damage", "accessibility_score",
    "weather_condition", "field_verification", "status", "disaster_level",
)


def _now() -> datetime:
    return datetime.now(UTC)


def _parse_ts(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def input_fingerprint(incident: dict[str, Any]) -> str:
    payload = {k: incident.get(k) for k in _FINGERPRINT_FIELDS}
    payload["media_count"] = len(incident.get("media_urls") or [])
    raw = json.dumps(payload, sort_keys=True, default=str)
    return hashlib.sha256(raw.encode()).hexdigest()


def to_model(row: dict[str, Any] | None) -> IncidentAssessment | None:
    if not row:
        return None
    data = dict(row)
    for key in ("id", "incident_id"):
        data[key] = str(data.get(key))
    for key in ("created_at", "started_at", "completed_at"):
        if data.get(key) is not None:
            data[key] = str(data[key])
    if data.get("priority_score") is not None:
        data["priority_score"] = float(data["priority_score"])
    completed = _parse_ts(data.get("completed_at"))
    data["is_stale"] = bool(
        data.get("status") in USABLE_STATUSES
        and completed is not None
        and _now() - completed > timedelta(hours=setting("STALE_ASSESSMENT_HOURS"))
    )
    return IncidentAssessment.model_validate(data)


def fail_stale_runs(supabase: Any, incident_id: str) -> None:
    cutoff = (_now() - timedelta(minutes=STALE_RUN_MINUTES)).isoformat()
    try:
        (
            supabase.table(TABLE)
            .update({"status": "failed", "error": "Run did not finish (marked stale)", "completed_at": _now().isoformat()})
            .eq("incident_id", incident_id)
            .in_("status", list(ACTIVE_STATUSES))
            .lt("created_at", cutoff)
            .execute()
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("assessment stale-run cleanup failed for %s: %s", incident_id, exc)


def get_active(supabase: Any, incident_id: str) -> dict[str, Any] | None:
    res = (
        supabase.table(TABLE)
        .select("*")
        .eq("incident_id", incident_id)
        .in_("status", list(ACTIVE_STATUSES))
        .limit(1)
        .execute()
    )
    rows = res.data or []
    return rows[0] if rows else None


def get_by_idempotency_key(supabase: Any, incident_id: str, key: str) -> dict[str, Any] | None:
    res = (
        supabase.table(TABLE)
        .select("*")
        .eq("incident_id", incident_id)
        .eq("idempotency_key", key)
        .limit(1)
        .execute()
    )
    rows = res.data or []
    return rows[0] if rows else None


def latest(supabase: Any, incident_id: str, statuses: tuple[str, ...] | None = None) -> dict[str, Any] | None:
    q = supabase.table(TABLE).select("*").eq("incident_id", incident_id)
    if statuses:
        q = q.in_("status", list(statuses))
    res = q.order("version", desc=True).limit(1).execute()
    rows = res.data or []
    return rows[0] if rows else None


def history(supabase: Any, incident_id: str, limit: int = 20) -> list[dict[str, Any]]:
    res = (
        supabase.table(TABLE)
        .select("*")
        .eq("incident_id", incident_id)
        .order("version", desc=True)
        .limit(limit)
        .execute()
    )
    return list(res.data or [])


def latest_usable_for_incidents(supabase: Any, incident_ids: list[str]) -> dict[str, dict[str, Any]]:
    """Latest row per incident (any status) — one query, reduced in code."""
    if not incident_ids:
        return {}
    res = (
        supabase.table(TABLE)
        .select("*")
        .in_("incident_id", incident_ids)
        .order("version", desc=True)
        .execute()
    )
    latest_any: dict[str, dict[str, Any]] = {}
    latest_ok: dict[str, dict[str, Any]] = {}
    for row in res.data or []:
        iid = str(row.get("incident_id"))
        latest_any.setdefault(iid, row)
        if row.get("status") in USABLE_STATUSES:
            latest_ok.setdefault(iid, row)
    # Prefer an in-flight/failed newest row only when no usable one exists.
    return {iid: latest_ok.get(iid, row) for iid, row in latest_any.items()}


def create_run(
    supabase: Any,
    *,
    incident: dict[str, Any],
    trigger: str,
    requested_by: str | None,
    idempotency_key: str | None,
) -> tuple[dict[str, Any], bool]:
    """Create (or return the existing) run. Returns (row, created)."""
    incident_id = str(incident["id"])
    fail_stale_runs(supabase, incident_id)

    if idempotency_key:
        existing = get_by_idempotency_key(supabase, incident_id, idempotency_key)
        if existing:
            return existing, False
    active = get_active(supabase, incident_id)
    if active:
        return active, False

    fingerprint = input_fingerprint(incident)
    if trigger == "incident_updated":
        last_ok = latest(supabase, incident_id, USABLE_STATUSES)
        if last_ok and last_ok.get("input_fingerprint") == fingerprint:
            return last_ok, False

    last = latest(supabase, incident_id)
    version = int(last.get("version") or 0) + 1 if last else 1
    payload: dict[str, Any] = {
        "incident_id": incident_id,
        "version": version,
        "status": "queued",
        "trigger": trigger,
        "requested_by_user_id": requested_by,
        "idempotency_key": idempotency_key,
        "input_fingerprint": fingerprint,
    }
    try:
        res = supabase.table(TABLE).insert(payload).execute()
    except Exception as exc:  # unique-index race: another request won
        logger.info("assessment create raced for %s: %s", incident_id, exc)
        active = get_active(supabase, incident_id)
        if active:
            return active, False
        if idempotency_key:
            existing = get_by_idempotency_key(supabase, incident_id, idempotency_key)
            if existing:
                return existing, False
        raise HTTPException(status_code=409, detail="An analysis is already being created for this incident.") from exc
    rows = res.data or []
    if not rows:
        raise HTTPException(status_code=500, detail="Could not create analysis record.")
    return rows[0], True


def claim_run(supabase: Any, assessment_id: str) -> dict[str, Any] | None:
    """queued → processing. Returns the row if THIS worker claimed it."""
    res = (
        supabase.table(TABLE)
        .update({"status": "processing", "started_at": _now().isoformat()})
        .eq("id", assessment_id)
        .eq("status", "queued")
        .execute()
    )
    rows = res.data or []
    return rows[0] if rows else None


def finish_run(supabase: Any, assessment_id: str, payload: dict[str, Any]) -> dict[str, Any] | None:
    body = dict(payload)
    body["completed_at"] = _now().isoformat()

    def _write(b: dict[str, Any]) -> Any:
        return supabase.table(TABLE).update(b).eq("id", assessment_id).eq("status", "processing").execute()

    try:
        res = _write(body)
    except Exception as exc:  # noqa: BLE001
        # Until migration 20261015_assessment_credibility.sql is applied the
        # column does not exist; save everything else rather than fail the run.
        if "credibility" not in body or "credibility" not in str(exc):
            raise
        logger.warning("incident_assessments.credibility column missing (apply migration); saving without it.")
        body.pop("credibility")
        res = _write(body)
    rows = res.data or []
    return rows[0] if rows else None


__all__ = [
    "ACTIVE_STATUSES",
    "USABLE_STATUSES",
    "STALE_ASSESSMENT_HOURS",
    "create_run",
    "claim_run",
    "finish_run",
    "get_active",
    "history",
    "input_fingerprint",
    "latest",
    "latest_usable_for_incidents",
    "to_model",
]
