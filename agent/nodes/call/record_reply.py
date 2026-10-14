"""Call node 4: ``record_reply`` (pure code).

Adds the assistant's final reply to the checkpointed ``utterances`` so the next
turn's prompt sees what was already said (and which places were suggested),
not just the caller's side. Also keeps ``steps`` filled for older clients that
read the reply from there.
"""

from __future__ import annotations

from agent.state.call_state import CallState


def record_reply(state: CallState) -> CallState:
    reply = (state.get("reply") or "").strip()
    if state.get("active") is False or not reply:
        state["steps"] = []
        return state
    state["steps"] = [reply]
    state["utterances"] = [*(state.get("utterances") or []), {"role": "assistant", "content": reply}]
    return state


__all__ = ["record_reply"]
