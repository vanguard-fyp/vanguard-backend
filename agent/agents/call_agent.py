"""AI Emergency Call Agent entry point (Req 7, 12.1).

Public, synchronous entry functions for the AI emergency-call agent:

* :func:`handle_call_turn` — runs the per-turn graph (receive -> guidance ->
  extract) for a single caller utterance and returns a validated
  :class:`~agent.models.schemas.EmergencyCallTurnResult`.
* :func:`request_handover` — the caller asks for a human; emits the structured
  handover signal and closes the AI ``voice_rooms`` row (Req 7.6, 7.7).
* :func:`end_call` — writes the end-of-session summary via the logger (Req 7.5).

Offline / no-DB behaviour
=========================
``handle_call_turn`` performs no DB or network access of its own. The guidance
and extraction nodes call the LLM lazily and fall back deterministically on any
failure, so a turn always returns a validated result even without a Gemini key
or network (the LLM may be monkeypatched to fail in tests). The handover helper
touches ``voice_rooms`` via ``require_supabase`` and degrades gracefully when the
write cannot be delivered.
"""

from __future__ import annotations

from typing import Any

from agent.graphs.call_graph import build_call_graph
from agent.models.schemas import EmergencyCallTurnResult
from agent.nodes.call import end_session, handover
from agent.state.call_state import CallState

_EXTRACTION_KEYS = ("location", "hazard_type")


def _ensure_extracted(value: Any) -> dict[str, Any]:
    """Return a dict that always carries both extraction keys (Req 7.3)."""
    base: dict[str, Any] = dict(value) if isinstance(value, dict) else {}
    return {key: base.get(key) for key in _EXTRACTION_KEYS}


def handle_call_turn(
    room_id: str,
    utterance: str,
    *,
    is_ai: bool = True,
    thread_id: str | None = None,
    origin: dict[str, Any] | None = None,
) -> EmergencyCallTurnResult:
    """Run one per-turn emergency-call cycle and return a validated result.

    Args:
        room_id: The ``voice_rooms`` id; also the conversation-memory key.
        utterance: The caller's incoming message for this turn.
        is_ai: Whether the room is flagged for AI handling. When ``False`` the
            guard in ``receive_utterance`` blocks the turn (no guidance, no
            ingest) and an empty-step result is returned (Req 7.1).
        thread_id: Optional checkpoint thread id; defaults to ``room_id``.
        origin: The caller's GPS position ``{"lat", "lng"}``, used to find real
            nearby places. When omitted the last position of this call is reused.

    Returns:
        A validated :class:`EmergencyCallTurnResult` with the spoken ``reply``,
        any ``places`` found, ``steps`` (<= 3),
        an ``extracted`` dict containing both ``location`` and ``hazard_type``
        keys, and the handover flags (``handover_requested`` is ``False`` here —
        handover is driven by :func:`request_handover`).
    """
    resolved_thread_id = thread_id or room_id

    initial: CallState = {
        "thread_id": resolved_thread_id,
        "room_id": room_id,
        "is_ai": is_ai,
        "room_status": "active",
        "utterance": utterance,
    }
    if origin:
        initial["origin"] = origin

    graph = build_call_graph()
    final: dict[str, Any] = graph.invoke(
        initial, config={"configurable": {"thread_id": resolved_thread_id}}
    )

    steps = [s for s in (final.get("steps") or []) if isinstance(s, str)]
    intent = final.get("intent")

    return EmergencyCallTurnResult(
        steps=steps[:3],
        extracted=_ensure_extracted(final.get("extracted")),
        handover_requested=bool(final.get("handover_requested", False)),
        handover_delivered=final.get("handover_delivered"),
        reply=final.get("reply") or None,
        intent=intent,
        places=final.get("places") or [],
        handover_suggested=intent == "handover",
        ai_answered=final.get("ai_answered"),
    )


def request_handover(
    room_id: str,
    *,
    requester_id: str | None = None,
    extracted: dict[str, Any] | None = None,
    thread_id: str | None = None,
) -> EmergencyCallTurnResult:
    """Request human handover for a room (Req 7.6, 7.7).

    Emits the structured handover signal and closes the AI ``voice_rooms`` row;
    the mobile app then re-queues the caller for a human, who is matched into a
    new room. On delivery failure the AI session stays active and the caller is
    notified (surfaced in the logs and the returned state), per Req 7.7.

    Args:
        room_id: The ``voice_rooms`` id to hand over.
        requester_id: The caller/requester id, recorded in the signal.
        extracted: The latest extracted ``{location, hazard_type}`` object to
            attach to the handover signal.

    Returns:
        A validated :class:`EmergencyCallTurnResult` reflecting whether handover
        was delivered (``handover_delivered``).
    """
    state: CallState = {
        "thread_id": thread_id or room_id,
        "room_id": room_id,
        "requester_id": requester_id,
        "handover_requested": True,
        "extracted": _ensure_extracted(extracted),
    }

    final = handover(state)

    return EmergencyCallTurnResult(
        steps=[],
        extracted=_ensure_extracted(final.get("extracted")),
        handover_requested=True,
        handover_delivered=final.get("handover_delivered"),
    )


def end_call(
    room_id: str,
    *,
    requester_id: str | None = None,
    final_status: str = "completed",
    extracted: dict[str, Any] | None = None,
    thread_id: str | None = None,
) -> EmergencyCallTurnResult:
    """End an AI emergency-call session and write the summary (Req 7.5).

    Args:
        room_id: The ``voice_rooms`` id of the ending session.
        requester_id: The caller/requester id, logged in the summary.
        final_status: The final session status (default ``completed``).
        extracted: The final extracted ``{location, hazard_type}`` object.
        thread_id: Optional checkpoint thread id; defaults to ``room_id``.

    Returns:
        A validated :class:`EmergencyCallTurnResult` carrying the final
        ``extracted`` object (no new guidance on session end).
    """
    state: CallState = {
        "thread_id": thread_id or room_id,
        "room_id": room_id,
        "requester_id": requester_id,
        "final_status": final_status,
        "extracted": _ensure_extracted(extracted),
    }

    final = end_session(state)

    return EmergencyCallTurnResult(
        steps=[],
        extracted=_ensure_extracted(final.get("extracted")),
        handover_requested=False,
        handover_delivered=None,
    )


__all__ = ["handle_call_turn", "request_handover", "end_call"]
