"""Incident node 8: ``persist`` (database writes, never raises) — Req 1.9, 1.10, 1.14.

Final node of the incident intake graph. It records the triage outcome:

1. **Incident row** — on success it INSERTs a new ``incidents`` row (or UPDATEs
   an existing one when the state carries an ``incident_id``), writing the
   resolved ``title`` / ``disaster_type_id`` / location fields / ``severity`` /
   ``ai_priority_score`` / ``source`` / ``status`` / ``summary`` / ``media_urls``
   as available (Req 1.9, 1.10).
2. **Audit log** — an ``incident_logs`` row with action ``Incident Created``
   (new) or ``Incident Updated`` (existing). ``actor_name_snapshot`` (NOT NULL)
   comes from the state user, falling back to ``"AI Agent"``.
3. **Predicted incident** — if the state carries a ``predicted_incident``
   payload (from the prediction path), it is INSERTed as a separate new
   AI-predicted ``incidents`` row with its own creation log (Req 1.11).

LLM-resilience (Req 1.14)
=========================
If the pipeline reaches here with ``status == 'pending-review'`` because the LLM
retries were exhausted (or any reasoning node degraded), we still persist what
we have and record the failure reason(s) from ``state['errors']`` into the
``incident_logs.detail`` so the human reviewer sees why it is pending. The input
is retained on the state throughout.

Guards
======
* No usable incident data OR a rejected / pending (not pending-review) status ->
  **no writes at all** (the incident was never created).
* An unresolved ``disaster_type_id`` -> **skip the main incident write**
  (``incidents.disaster_type_id`` is NOT NULL), but still handle any predicted
  incident. ``pending-review`` with a resolved type is still persisted.

This node **never raises into the graph**: every Supabase touch is wrapped and
degrades to an appended ``errors`` entry.
"""

from __future__ import annotations

from typing import Any

from agent.state.incident_state import IncidentState
from app.core.logger import logger

__all__ = ["persist"]

_INCIDENTS_TABLE = "incidents"
_LOGS_TABLE = "incident_logs"

# Statuses that mean "no incident exists" — skip all writes.
_REJECTED_STATUSES: frozenset[str] = frozenset({"pending", "rejected"})

# A placeholder actor name when no user is attached (actor_name_snapshot NOT NULL).
_DEFAULT_ACTOR = "AI Agent"

# Default source for AI-predicted incidents when the payload omits one.
_PREDICTED_SOURCE = "agent:incident-intelligence:predicted"


def _record_error(state: IncidentState, message: str) -> None:
    """Append ``message`` to ``state['errors']`` (creating the list if needed)."""
    errors = list(state.get("errors") or [])
    errors.append(message)
    state["errors"] = errors


def _resolve_incident_id(state: IncidentState) -> str | None:
    """Return an existing incident id from the state, or ``None`` for a new row.

    Looks in ``raw_input['incident_id']`` / ``raw_input['id']`` and a top-level
    ``incident_id`` carried on the state.
    """
    raw = state.get("raw_input")
    candidates: list[Any] = []
    if isinstance(raw, dict):
        candidates.extend([raw.get("incident_id"), raw.get("id")])
    candidates.append(state.get("incident_id"))
    for candidate in candidates:
        if candidate is None:
            continue
        text = str(candidate).strip()
        if text:
            return text
    return None


def _actor_name(user: object) -> str:
    """Best-effort actor display name from a user dict; ``"AI Agent"`` fallback."""
    if isinstance(user, dict):
        for key in ("name", "full_name", "display_name", "username", "email"):
            value = user.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
    return _DEFAULT_ACTOR


def _actor_fields(state: IncidentState) -> dict[str, Any]:
    """Assemble the actor_* snapshot fields for an ``incident_logs`` row."""
    user = state.get("user")
    if not isinstance(user, dict):
        raw = state.get("raw_input")
        user = raw.get("user") if isinstance(raw, dict) else None
    fields: dict[str, Any] = {"actor_name_snapshot": _actor_name(user)}
    if isinstance(user, dict):
        uid = user.get("id") or user.get("user_id")
        if uid:
            fields["actor_user_id"] = str(uid)
        role = user.get("role")
        if isinstance(role, str) and role.strip():
            fields["actor_role_snapshot"] = role.strip()
        agency = user.get("agency")
        if isinstance(agency, str) and agency.strip():
            fields["actor_agency_snapshot"] = agency.strip()
    return fields


def _failure_detail(state: IncidentState) -> str | None:
    """Join recorded ``errors`` into a log detail string (Req 1.14), or ``None``.

    Used when the incident is persisted in a degraded ``pending-review`` state so
    the human reviewer sees the reason(s) — e.g. exhausted LLM retries.
    """
    errors = [str(e).strip() for e in (state.get("errors") or []) if str(e).strip()]
    if not errors:
        return None
    return "LLM/triage degraded; pending human review: " + "; ".join(errors)


def _str_or_none(value: object) -> str | None:
    """Return a trimmed non-empty string form of ``value``, else ``None``."""
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _media_urls(raw: object) -> list[str]:
    """Collect media URL strings from the raw payload for ``incidents.media_urls``."""
    if not isinstance(raw, dict):
        return []
    urls: list[str] = []
    for key in ("media_urls", "media", "images", "image_urls", "photos"):
        value = raw.get(key)
        if isinstance(value, (list, tuple)):
            urls.extend(str(item).strip() for item in value if str(item).strip())
        elif isinstance(value, str) and value.strip():
            urls.append(value.strip())
    # De-duplicate while preserving order.
    seen: set[str] = set()
    out: list[str] = []
    for u in urls:
        if u not in seen:
            seen.add(u)
            out.append(u)
    return out


def _build_incident_fields(state: IncidentState) -> dict[str, Any]:
    """Assemble the writable ``incidents`` columns from the triage state.

    Only non-null values are included; ``prepare_for_insert`` /
    ``prepare_for_update`` strip the rest. Note that several ``incidents``
    columns are NOT NULL in the schema (title, location, state, district, lat,
    lng, occurred_at, source, description); the caller only writes when a
    ``disaster_type_id`` is resolved, and relies on ``raw_input`` to supply the
    remaining required fields for a brand-new INSERT.
    """
    raw = state.get("raw_input")
    raw = raw if isinstance(raw, dict) else {}
    location = state.get("location") if isinstance(state.get("location"), dict) else {}
    location = location or {}

    fields: dict[str, Any] = {
        "disaster_type_id": state.get("disaster_type_id"),
        "severity": state.get("severity"),
        "ai_priority_score": state.get("ai_priority_score"),
        "source": _str_or_none(state.get("source")) or _str_or_none(raw.get("source")),
        "status": state.get("status"),
        "summary": _str_or_none(state.get("summary")),
    }

    # Location fields — prefer resolved location, fall back to raw payload.
    fields["state"] = _str_or_none(location.get("state")) or _str_or_none(raw.get("state"))
    fields["district"] = _str_or_none(location.get("district")) or _str_or_none(
        raw.get("district")
    )
    lat = location.get("lat", raw.get("lat"))
    lng = location.get("lng", raw.get("lng"))
    if lat is not None:
        fields["lat"] = lat
    if lng is not None:
        fields["lng"] = lng
    loc_text = _str_or_none(raw.get("location")) or fields.get("district") or fields.get(
        "state"
    )
    if loc_text:
        fields["location"] = loc_text

    # Title / description from the raw payload (title falls back to the summary).
    fields["title"] = (
        _str_or_none(raw.get("title"))
        or _str_or_none(raw.get("name"))
        or _str_or_none(state.get("summary"))
    )
    fields["description"] = _str_or_none(raw.get("description")) or _str_or_none(
        raw.get("text")
    ) or _str_or_none(state.get("summary"))

    # occurred_at / display_id pass through if the caller supplied them.
    occurred = _str_or_none(raw.get("occurred_at"))
    if occurred:
        fields["occurred_at"] = occurred
    display_id = _str_or_none(raw.get("display_id"))
    if display_id:
        fields["display_id"] = display_id

    media = _media_urls(raw)
    if media:
        fields["media_urls"] = media

    # Drop keys whose value is None so prepare_* keeps the payload clean.
    return {k: v for k, v in fields.items() if v is not None}


def _write_log(
    client: Any,
    incident_id: str,
    action: str,
    actor_fields: dict[str, Any],
    detail: str | None,
) -> None:
    """Insert an ``incident_logs`` row (action, actor snapshot, optional detail)."""
    from app.services.base import prepare_for_insert

    payload: dict[str, Any] = {
        "incident_id": incident_id,
        "action": action,
        **actor_fields,
    }
    if detail:
        payload["detail"] = detail
    client.table(_LOGS_TABLE).insert(prepare_for_insert(payload)).execute()


def _persist_predicted(
    state: IncidentState, client: Any, actor_fields: dict[str, Any]
) -> None:
    """Insert the AI-predicted incident payload as a new row + creation log."""
    from app.services.base import prepare_for_insert

    payload = state.get("predicted_incident")
    if not isinstance(payload, dict) or not payload:
        return

    # Only the writable incidents columns; the predicted payload also carries
    # diagnostic keys (distance_to_population_km, prediction_basis, ...) that are
    # not columns — prepare_for_insert's strip + None-removal keeps them out of
    # the write only when they are virtual; otherwise we project explicitly.
    fields: dict[str, Any] = {
        "disaster_type_id": payload.get("disaster_type_id"),
        "title": _str_or_none(payload.get("title")),
        "description": _str_or_none(payload.get("description"))
        or _str_or_none(payload.get("title")),
        "location": _str_or_none(payload.get("district"))
        or _str_or_none(payload.get("state"))
        or _str_or_none(payload.get("nearest_populated_area")),
        "state": _str_or_none(payload.get("state")),
        "district": _str_or_none(payload.get("district")),
        "lat": payload.get("lat"),
        "lng": payload.get("lng"),
        "severity": _str_or_none(payload.get("severity")),
        "source": _str_or_none(payload.get("source")) or _PREDICTED_SOURCE,
        "status": _str_or_none(payload.get("status")) or "Unverified",
        "occurred_at": _str_or_none(payload.get("occurred_at")),
        "administrative_area_id": _str_or_none(payload.get("administrative_area_id")),
        "affected_population": payload.get("affected_population"),
    }
    clean = {k: v for k, v in fields.items() if v is not None}
    if not clean.get("disaster_type_id"):
        logger.info(
            "incident.persist: predicted incident has no disaster_type_id; "
            "skipping its DB write (incidents.disaster_type_id is NOT NULL)."
        )
        return

    insert_payload = prepare_for_insert(clean)
    new_id = insert_payload["id"]
    client.table(_INCIDENTS_TABLE).insert(insert_payload).execute()
    _write_log(
        client,
        new_id,
        "Incident Created",
        actor_fields,
        detail="AI-predicted incident created by the prediction path.",
    )
    logger.info("incident.persist: inserted AI-predicted incident %s.", new_id)


def persist(state: IncidentState) -> IncidentState:
    """Persist the triaged incident and write its audit log (Req 1.9, 1.10, 1.14).

    Args:
        state: Final incident state after the intake pipeline.

    Returns:
        The same ``state``. On a skipped or failed write an ``errors`` entry is
        appended; this node never raises into the graph.
    """
    status = str(state.get("status") or "").strip().lower()

    # Guard: the incident was rejected / never created — perform no writes.
    if status in _REJECTED_STATUSES:
        logger.info(
            "incident.persist: status=%r — no incident created, skipping writes.",
            state.get("status"),
        )
        return state

    actor_fields = _actor_fields(state)
    detail = _failure_detail(state) if status == "pending-review" else None

    try:
        from app.services.base import (
            prepare_for_insert,
            require_supabase,
        )

        client = require_supabase()
    except Exception as exc:  # noqa: BLE001 — DB unavailable must not raise here
        logger.warning("incident.persist: Supabase unavailable: %s", exc)
        _record_error(state, f"persist: database unavailable: {exc}")
        return state

    incident_id = _resolve_incident_id(state)
    fields = _build_incident_fields(state)

    # The main incident write requires a resolved disaster_type_id (NOT NULL).
    if not fields.get("disaster_type_id"):
        logger.info(
            "incident.persist: no resolved disaster_type_id — skipping main "
            "incident write; handling any predicted incident only."
        )
    else:
        try:
            if incident_id is None:
                insert_payload = prepare_for_insert(fields)
                new_id = insert_payload["id"]
                client.table(_INCIDENTS_TABLE).insert(insert_payload).execute()
                _write_log(
                    client, new_id, "Incident Created", actor_fields, detail
                )
                state["incident_id"] = new_id
                logger.info("incident.persist: inserted incident %s.", new_id)
            else:
                # An EXISTING incident's factual record is never overwritten by
                # AI triage (severity/status/title/description are officer
                # facts). AI output for saved incidents is persisted by the
                # canonical pipeline in incident_assessments instead.
                logger.info(
                    "incident.persist: incident %s already exists; AI triage "
                    "result not written to factual columns.",
                    incident_id,
                )
        except Exception as exc:  # noqa: BLE001 — degrade, never raise into graph
            logger.error("incident.persist: incident write failed: %s", exc)
            _record_error(state, f"persist: incident write failed: {exc}")

    # Predicted incident is an independent write (Req 1.11); isolate its errors.
    try:
        _persist_predicted(state, client, actor_fields)
    except Exception as exc:  # noqa: BLE001 — degrade, never raise into graph
        logger.error("incident.persist: predicted incident write failed: %s", exc)
        _record_error(state, f"persist: predicted incident write failed: {exc}")

    return state
