"""Call node 4: ``handover`` (guarded human handover, Req 7.6, 7.7).

Handles a caller's request for a human responder. This is a LangGraph-style node
reading ``state['handover_requested']`` so it can be wired into the graph or
invoked explicitly by the agent entry point.

On request (Req 7.6)
====================
1. Emit a structured handover signal onto ``state['handover_signal']`` for the
   human matching flow (logged with the extracted call details).
2. Close the AI room via ``require_supabase`` (``status = completed`` +
   ``ended_at``). The caller is re-queued by the mobile matching flow, which
   pairs them with a helper in a NEW human room (``match_users_atomic`` always
   inserts a fresh row). The AI room is not re-used: flipping ``is_ai`` to
   ``false`` on it would violate ``chk_room_participants_valid`` (a non-AI room
   needs a ``helper_id``, and AI rooms usually have none).

The row is matched on the ``room_id`` column (the app-facing Agora channel id
carried as ``state['room_id']``). ``voice_rooms`` has no ``updated_at`` column
(it is excluded from the auto-maintain trigger), so the generic
``prepare_for_update`` helper is deliberately NOT used here (it would stamp a
non-existent column and fail).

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


def _transcript(room_id: str) -> list[dict[str, Any]]:
    """The checkpointed call transcript for ``room_id`` (empty when unavailable)."""
    try:
        from agent.graphs.call_graph import build_call_graph

        snapshot = build_call_graph().get_state({"configurable": {"thread_id": str(room_id)}})
        turns = (snapshot.values or {}).get("utterances") or []
        return [t for t in turns if isinstance(t, dict)]
    except Exception as exc:  # noqa: BLE001 - notes are best effort
        logger.debug("call.handover: transcript unavailable for %s: %s", room_id, exc)
        return []


def _build_ai_context(state: CallState, signal: dict[str, Any]) -> dict[str, Any]:
    """Handover notes for the human helper (stored on ``voice_rooms.ai_context``)."""
    # The conversation may continue an earlier AI session (thread_id) in a new room.
    turns = _transcript(str(state.get("thread_id") or state.get("room_id")))
    caller = [str(t.get("content", "")).strip() for t in turns if t.get("role") == "caller"]
    advised = [str(t.get("content", "")).strip() for t in turns if t.get("role") == "assistant"]
    extracted = signal.get("extracted") or {}
    return {
        "location": extracted.get("location"),
        "hazard_type": extracted.get("hazard_type"),
        "caller_said": [c for c in caller if c][-3:],
        "ai_advised": advised[-1] if advised else None,
        "handed_over_at": signal.get("requested_at"),
    }


def handover(state: CallState) -> CallState:
    """Emit a handover signal and close the AI room on request (Req 7.6, 7.7).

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

    ai_context = _build_ai_context(state, signal)
    state["ai_context"] = ai_context

    try:
        client = require_supabase()

        def _close(payload: dict[str, Any]) -> None:
            # Close the AI room; the human call happens in a new matched room.
            # Match on room_id (app-facing channel id); no updated_at column.
            client.table(_VOICE_ROOMS_TABLE).update(payload).eq(
                "room_id", str(room_id)
            ).eq("status", "active").execute()

        payload = {"status": "completed", "ended_at": get_myr_now_iso(), "ai_context": ai_context}
        try:
            _close(payload)
        except Exception as exc:  # noqa: BLE001
            # Before migration 20261016_voice_room_ai_context.sql the column is
            # missing: still close the room, just without the notes.
            if "ai_context" not in str(exc):
                raise
            logger.warning("call.handover: voice_rooms.ai_context missing (apply migration); closing without notes.")
            payload.pop("ai_context")
            _close(payload)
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

    # Delivered: the AI session is closed; the caller is re-queued for a human.
    state["is_ai"] = False
    state["handover_delivered"] = True
    logger.info(
        "call.handover: emitted handover signal %s and closed AI room %s; "
        "caller re-queued for a human responder.",
        signal,
        room_id,
    )
    return state


__all__ = ["handover"]
