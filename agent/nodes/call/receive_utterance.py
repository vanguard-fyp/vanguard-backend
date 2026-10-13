"""Call node 1: ``receive_utterance`` (guard + ingest, Req 7.1).

This is the entry node of the per-turn call graph. It enforces the AI-session
guard and records the incoming caller utterance:

Guard (Req 7.1)
===============
The AI only proceeds while BOTH:

* ``state['is_ai']`` is ``True`` — the voice room is flagged for AI handling, and
* the room status is ``active`` — the room has not completed/cancelled.

When either condition fails the node sets ``state['active'] = False`` and returns
without appending the utterance or producing guidance. The downstream graph edges
are unconditional, but the guidance/extraction nodes short-circuit on
``active is False`` so no AI reasoning runs for a non-AI or closed room.

Ingest (Req 7.1)
================
When the guard passes, the utterance is appended both to the process-local
``conversation_memory`` (keyed by the room/thread id for multi-turn recall) and
to ``state['utterances']`` (the per-run transcript carried through the graph).

This node is pure code and performs no LLM or network calls.
"""

from __future__ import annotations

from app.core.logger import logger
from agent.memory.conversation import conversation_memory
from agent.state.call_state import CallState

_ACTIVE_STATUS = "active"


def _memory_key(state: CallState) -> str:
    """Resolve the conversation-memory key: prefer room_id, else thread_id."""
    room_id = state.get("room_id")
    if room_id:
        return str(room_id)
    return str(state.get("thread_id") or "")


def receive_utterance(state: CallState) -> CallState:
    """Guard the AI session and record the incoming utterance (Req 7.1).

    Args:
        state: Call state carrying ``is_ai``, ``room_status`` and the incoming
            ``utterance``.

    Returns:
        The same ``state``. ``active`` is set ``True`` and the utterance is
        appended (to ``conversation_memory`` and ``state['utterances']``) only
        when the room is an AI session with ``active`` status; otherwise
        ``active`` is ``False`` and no utterance is recorded.
    """
    is_ai = bool(state.get("is_ai", False))
    status = str(state.get("room_status", _ACTIVE_STATUS)).strip().lower()

    if not is_ai or status != _ACTIVE_STATUS:
        state["active"] = False
        logger.info(
            "call.receive_utterance: guard blocked turn for room %s "
            "(is_ai=%s, status=%s); no utterance ingested.",
            _memory_key(state),
            is_ai,
            status or "(unset)",
        )
        return state

    state["active"] = True

    utterance = str(state.get("utterance", "") or "").strip()
    if utterance:
        key = _memory_key(state)
        if key:
            conversation_memory.append(key, "caller", utterance)

        turns = list(state.get("utterances") or [])
        turns.append({"role": "caller", "content": utterance})
        state["utterances"] = turns

    return state


__all__ = ["receive_utterance"]
