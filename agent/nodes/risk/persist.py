"""Risk node 5: ``persist`` (database write with transactional intent, Req 2.8).

This final risk node records the deterministic scoring results for an incident:

1. Inserts a NEW row into ``incident_impact_snapshots`` capturing the projected
   affected population, the casualties count (from the scoring inputs when
   present, else ``0``), and the record timestamp.
2. Updates ``incidents.ai_priority_score`` for the same incident with the
   computed ``priority_score``.

Transactional intent (Req 2.8)
==============================
Supabase's REST client exposes no multi-statement transaction here, so this node
emulates all-or-nothing semantics in application code: the snapshot is inserted
first, then the incident update is attempted. If the incident update raises, the
just-inserted snapshot is rolled back with a best-effort delete so no partial
change is left behind. On any failure the node sets ``persistence_failed`` on the
state, appends an ``errors`` entry, and returns the state (it never raises into
the graph).

Guard — no ``incident_id`` on the state
=======================================
Risk scoring is also run standalone (e.g. during incident intake, or in tests)
with no backing incident row. When neither ``scoring_inputs['incident_id']`` nor
``incident_context['incident_id']`` is present, this node performs **no database
writes at all** — it simply carries the computed results through unchanged with
``persistence_failed`` left ``False``. This keeps the graph usable without a DB
and lets the standalone verification path run with ``incident_id=None`` without
touching Supabase.
"""

from __future__ import annotations

from typing import Any

from app.core.logger import logger
from agent.state.risk_state import RiskState
from app.services.base import (
    get_myr_now_iso,
    prepare_for_insert,
    prepare_for_update,
    require_supabase,
)

_SNAPSHOTS_TABLE = "incident_impact_snapshots"
_INCIDENTS_TABLE = "incidents"


def _resolve_incident_id(state: RiskState) -> str | None:
    """Return the incident id carried on the state, or ``None``.

    Looks first in ``scoring_inputs['incident_id']`` and then in an
    ``incident_context`` mapping, accepting any non-empty stringifiable value.
    """
    inputs = state.get("scoring_inputs") or {}
    context = state.get("incident_context") or {}
    if not isinstance(context, dict):
        context = dict[str, Any]()

    for candidate in (inputs.get("incident_id"), context.get("incident_id")):
        if candidate is None:
            continue
        text = str(candidate).strip()
        if text:
            return text
    return None


def _record_error(state: RiskState, message: str) -> None:
    """Append ``message`` to ``state['errors']`` (creating the list if needed)."""
    errors = list(state.get("errors") or [])
    errors.append(message)
    state["errors"] = errors


def persist(state: RiskState) -> RiskState:
    """Persist the risk results with transactional intent (Req 2.5, 2.6, 2.8).

    Args:
        state: Risk state carrying ``priority_score``, ``projection``,
            ``scoring_inputs`` and, when a backing incident exists, an
            ``incident_id`` (in ``scoring_inputs`` or ``incident_context``).

    Returns:
        The same ``state``. On a successful write (or when skipped because no
        incident id is present) ``persistence_failed`` is ``False``; on any
        write failure it is set ``True`` and an ``errors`` entry is appended.
    """
    # Default: nothing failed yet (and nothing to fail if we skip writes).
    state["persistence_failed"] = False

    incident_id = _resolve_incident_id(state)
    if incident_id is None:
        # Guard: no incident to attach to — carry results, perform no DB writes.
        logger.info(
            "risk.persist: no incident_id on state; skipping DB writes and "
            "carrying scoring results through unchanged."
        )
        return state

    inputs = state.get("scoring_inputs") or {}

    projection = state.get("projection")
    affected_population = max(0, int(projection)) if projection is not None else 0

    try:
        casualties_count = max(0, int(inputs.get("casualties_count", 0)))
    except (TypeError, ValueError):
        casualties_count = 0

    priority_score = state.get("priority_score")

    client = require_supabase()

    snapshot_payload: dict[str, Any] = prepare_for_insert(
        {
            "incident_id": incident_id,
            "affected_population": affected_population,
            "casualties_count": casualties_count,
            "recorded_at": get_myr_now_iso(),
        }
    )
    snapshot_id = snapshot_payload["id"]

    # --- Step 1: insert the impact snapshot ---------------------------------
    try:
        client.table(_SNAPSHOTS_TABLE).insert(snapshot_payload).execute()
    except Exception as exc:  # noqa: BLE001 - degrade gracefully, never raise
        logger.error(
            "risk.persist: snapshot insert failed for incident %s: %s",
            incident_id,
            exc,
        )
        state["persistence_failed"] = True
        _record_error(state, f"persist: snapshot insert failed: {exc}")
        return state

    # --- Step 2: update incidents.ai_priority_score -------------------------
    try:
        update_payload = prepare_for_update({"ai_priority_score": priority_score})
        client.table(_INCIDENTS_TABLE).update(update_payload).eq(
            "id", incident_id
        ).execute()
    except Exception as exc:  # noqa: BLE001 - degrade gracefully, never raise
        logger.error(
            "risk.persist: incident update failed for incident %s: %s; "
            "rolling back snapshot %s.",
            incident_id,
            exc,
            snapshot_id,
        )
        # Best-effort rollback of the snapshot so no partial change remains.
        try:
            client.table(_SNAPSHOTS_TABLE).delete().eq("id", snapshot_id).execute()
        except Exception as rollback_exc:  # noqa: BLE001
            logger.error(
                "risk.persist: rollback of snapshot %s also failed: %s",
                snapshot_id,
                rollback_exc,
            )
            _record_error(
                state,
                f"persist: snapshot rollback failed: {rollback_exc}",
            )
        state["persistence_failed"] = True
        _record_error(state, f"persist: incident update failed: {exc}")
        return state

    logger.info(
        "risk.persist: wrote snapshot %s and updated ai_priority_score=%s for "
        "incident %s.",
        snapshot_id,
        priority_score,
        incident_id,
    )
    return state


__all__ = ["persist"]
