"""Communication node 4: ``publish`` (GUARDED side effect, Req 5.4, 5.5).

This is the single place the Public Communication agent writes an active
``announcements`` row. It is **not** part of the automatic draft graph: drafting
only ever produces a ``requires-human-review`` draft, and publishing is a
separate, explicitly-invoked step that must clear the central authority gate
before any write occurs.

HIL + RBAC gate (Req 5.4, 5.5, 14.3, 14.4)
==========================================
Every call runs :func:`agent.guardrails.authority.authorize` for
``SideEffectAction.PUBLISH``. The write happens **iff** that check allows it —
meaning a matching recorded :class:`HILApproval` exists AND the operator holds a
permitted role. Otherwise:

* no row is written to ``announcements``, and
* ``state['error']`` is set to ``"approval required"`` (Req 5.4),

so the caller receives a structured denial rather than a silent failure.

On an allowed publish the draft is written through the shared Supabase write
helpers (``prepare_for_insert``, ``get_myr_now_iso``) with ``active=True``
(Req 5.5) and ``state['published']`` is set ``True``.
"""

from __future__ import annotations

import uuid
from typing import Any

from app.core.logger import logger
from agent.guardrails.authority import HILApproval, SideEffectAction, authorize
from agent.state.communication_state import CommunicationState

_ANNOUNCEMENTS_TABLE = "announcements"

# Error surfaced when the authority gate denies the publish (Req 5.4).
APPROVAL_REQUIRED_ERROR = "approval required"


def _build_display_id() -> str:
    """Generate a unique, human-readable announcement display id."""
    return f"ANN-{uuid.uuid4().hex[:8].upper()}"


def _resolve_target(state: CommunicationState, draft: dict[str, Any]) -> dict[str, Any]:
    """Map the draft's ``target_scope`` onto announcement target columns.

    Honours any explicit targeting supplied on the state (``target_state``,
    ``target_districts``, ``lat``/``lng``/``radius_km``), and satisfies the
    ``announcements`` CHECK constraint for the chosen ``target_type``:

    * ``State``    -> ``target_state`` required; no districts/coordinates.
    * ``District`` -> ``target_state`` + ``target_districts`` required.
    * ``Radius``   -> ``lat`` + ``lng`` + ``radius_km`` required.
    """
    scope = draft.get("target_scope", "District")
    district = state.get("district")
    affected_state = state.get("state") or state.get("target_state")

    target: dict[str, Any] = {"target_type": scope}

    if scope == "State":
        target["target_state"] = affected_state
    elif scope == "Radius":
        target["lat"] = state.get("lat")
        target["lng"] = state.get("lng")
        target["radius_km"] = state.get("radius_km")
    else:  # District (default)
        target["target_state"] = affected_state
        districts = state.get("target_districts")
        if not districts and district:
            districts = [district]
        target["target_districts"] = districts or []

    return target


def _record_error(state: CommunicationState, message: str) -> None:
    """Append ``message`` to ``state['errors']`` and set the publish error."""
    errors = list(state.get("errors") or [])
    errors.append(message)
    state["errors"] = errors
    state["error"] = message


def publish(
    state: CommunicationState,
    *,
    user_role: str,
    approval: HILApproval | None,
) -> CommunicationState:
    """Publish the reviewed advisory — only when the authority gate allows it.

    Args:
        state: Communication state carrying the ``draft`` and (for a write) an
            ``issued_by_user_id``.
        user_role: The operator's RBAC role string (normalised by the authority
            gate).
        approval: The recorded HIL approval for this publish, or ``None``.

    Returns:
        The same ``state``. On an allowed publish ``published`` is ``True`` and
        the ``announcements`` row id is set on ``announcement_id``. On a denied
        publish (missing/mismatched approval or insufficient role) ``published``
        is ``False``, no row is written, and ``error`` is ``"approval
        required"`` (Req 5.4).
    """
    state["published"] = False

    # --- Authority gate: HIL approval AND permitted role (Req 5.4) ----------
    outcome = authorize(SideEffectAction.PUBLISH, user_role, approval)
    if not outcome.allowed:
        logger.warning(
            "communication.publish: denied (%s); no announcements write.",
            outcome.reason,
        )
        _record_error(state, APPROVAL_REQUIRED_ERROR)
        return state

    draft = state.get("draft")
    if not draft:
        # Nothing to publish — guard against publishing an empty/absent draft.
        logger.warning(
            "communication.publish: approved but no draft present; nothing to "
            "write."
        )
        _record_error(state, "no draft to publish")
        return state

    issued_by_user_id = state.get("issued_by_user_id")
    if not issued_by_user_id:
        logger.warning(
            "communication.publish: approved but issued_by_user_id missing; "
            "cannot write announcement."
        )
        _record_error(state, "issued_by_user_id required to publish")
        return state

    # --- Allowed: write the active announcement row (Req 5.5) ---------------
    from app.services.base import (
        get_myr_now_iso,
        prepare_for_insert,
        require_supabase,
    )

    payload: dict[str, Any] = {
        "display_id": _build_display_id(),
        "title": draft.get("title"),
        "category": draft.get("category"),
        "severity": draft.get("severity"),
        "content": draft.get("body"),
        "issued_by_user_id": issued_by_user_id,
        "active": True,  # Req 5.5
        "issued_at": get_myr_now_iso(),
    }
    payload.update(_resolve_target(state, draft))

    # Re-validate targeting against canonical administrative areas at publish
    # time (same rule as POST /announcements). Invalid targets publish nothing.
    try:
        from app.services.announcement.announcement_service import canonicalise_targets

        payload.update(
            canonicalise_targets(
                payload.get("target_type"), payload.get("target_state"), payload.get("target_districts")
            )
        )
    except Exception as exc:  # noqa: BLE001 - HTTPException or data error
        detail = getattr(exc, "detail", str(exc))
        logger.warning("communication.publish: invalid targeting: %s", detail)
        _record_error(state, f"publish rejected: invalid targeting ({detail})")
        return state

    try:
        client = require_supabase()
        insert_payload = prepare_for_insert(payload)
        client.table(_ANNOUNCEMENTS_TABLE).insert(insert_payload).execute()
    except Exception as exc:  # noqa: BLE001 - degrade gracefully, never raise
        logger.error("communication.publish: announcements insert failed: %s", exc)
        _record_error(state, f"publish failed: {exc}")
        return state

    state["published"] = True
    state["announcement_id"] = insert_payload["id"]
    state["error"] = None

    # Same as POST /announcements: queue the citizen push (the worker sends it).
    from app.services.notification import push_service

    push_service.push_for_announcement(insert_payload, created_by=issued_by_user_id)
    logger.info(
        "communication.publish: wrote active announcement %s (category=%s).",
        insert_payload["id"],
        payload.get("category"),
    )
    return state


__all__ = ["publish", "APPROVAL_REQUIRED_ERROR"]
