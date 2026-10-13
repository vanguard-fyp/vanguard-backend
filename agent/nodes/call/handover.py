"""Call node 4: ``handover`` (guarded human handover, Req 7.6, 7.7).

Handles a caller's request for a human responder. This is a LangGraph-style node
reading ``state['handover_requested']`` so it can be wired into the graph or
invoked explicitly by the agent entry point.

On request (Req 7.6)
====================
1. Emit a structured handover signal onto ``state['handover_signal']`` for the
   human matching flow (the queue consumer picks this up).
2. Flip ``voice_rooms.is_ai`` to ``false`` for the room via ``require_supabase``
   while RETAINING ``status = active`` (the room stays open for the human).

The row is matched on the ``room_id`` column (the app-facing Agora channel id
carried as ``state['room_id']``), and the update payload sets only ``is_ai`` —
``voice_rooms`` has no ``updated_at`` column (it is excluded from the
auto-maintain trigger), so the generic ``prepare_for_update`` helper is
deliberately NOT used here (it would stamp a non-existent column and fail).

Delivery failure (Req 7.7)
==========================
If the signal cannot be delivered (the ``voice_rooms`` update raises), the node:

* keeps the AI session active (``is_ai`` stays effectively true from the caller's
  perspective — the DB toggle did not take),
* sets ``handover_delivered = False`` and a caller-facing ``caller_notice`` that
  human handover is currently unavailable,
* logs an error via the existing logger.

The node never raises into the graph. When no handover was requested it is a
no-op (``handover_delivered`` left unset / ``None``).
"""

from __future__ import annotations

from typing import Any

from app.core.logger import logger
from agent.state.call_state import CallState
from app.services.base import get_myr_now_iso, require_supabase

_VOICE_ROOMS_TABLE = "voice_rooms"
_HANDOVER_UNAVAILABLE_NOTICE = (
    "Human handover is currently unavailable; staying with you on the AI "
    "assistant while we keep trying to connect a responder."
)


def _build_handover_signal(state: CallState) -> dict[str, Any]:
    """Build the structured signal emitted to the human matching flow."""
    extracted = state.get("extracted") if isinstance(state.get("extracted"), dict) else {}
    return {
        "type": "human_handover_requested",
        "room_id": state.get("room_id"),
        "requester_id": state.get("requester_id"),
        "extracted": extracted,
        "requested_at": get_myr_now_iso(),
    }


def handover(state: CallState) -> CallState:
    """Emit a handover signal and flip ``is_ai`` on request (Req 7.6, 7.7).

    Args:
        state: Call state. Acts only when ``handover_requested`` is truthy.

    Returns:
        The same ``state`` with ``handover_signal``, ``handover_delivered`` and
        (on failure) ``caller_notice`` set.
    """
    if not state.get("handover_requested"):
        # No request this turn — nothing to hand over.
        return state

    signal = _build_handover_signal(state)
    state["handover_signal"] = signal

    room_id = state.get("room_id")
    if not room_id:
        # Cannot target a DB row without a room id — treat as undeliverable.
        logger.error(
            "call.handover: handover requested but no room_id on state; "
            "keeping AI session active and notifying caller (Req 7.7)."
        )
        state["handover_delivered"] = False
        state["caller_notice"] = _HANDOVER_UNAVAILABLE_NOTICE
        return state

    try:
        client = require_supabase()
        # Req 7.6: set is_ai false, retain status active (do NOT touch status).
        # Match on room_id (app-facing channel id); no updated_at column exists.
        client.table(_VOICE_ROOMS_TABLE).update({"is_ai": False}).eq(
            "room_id", str(room_id)
        ).execute()
    except Exception as exc:  # noqa: BLE001 - degrade gracefully, never raise
        # Req 7.7: keep AI session active, notify caller, log the error.
        logger.error(
            "call.handover: handover signal could not be delivered for room "
            "%s (%s); keeping AI session active and notifying caller.",
            room_id,
            exc,
        )
        state["handover_delivered"] = False
        state["caller_notice"] = _HANDOVER_UNAVAILABLE_NOTICE
        return state

    # Delivered: the human matching flow now owns the room, status stays active.
    state["is_ai"] = False
    state["handover_delivered"] = True
    logger.info(
        "call.handover: emitted handover signal and set is_ai=false for room "
        "%s (status retained active).",
        room_id,
    )
    return state


__all__ = ["handover"]
