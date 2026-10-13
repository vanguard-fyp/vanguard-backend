"""Multi-turn conversation memory for the agent layer (Req 15.1, 15.2, 15.3).

``ConversationMemory`` holds short-lived, multi-turn chat history keyed by a
session/thread id. It is used by the AI Emergency Call agent and the copilot
workflow to retain the running dialogue within a session.

IMPORTANT: this store is **process-local and in-memory only**. History lives in
the Python process and is not shared across workers and does not survive a
restart. Durable, resumable graph state is the job of the LangGraph checkpointer
(see ``agent.memory.checkpointer``); this class is deliberately a lightweight
conversational scratchpad, not a system of record.
"""

from __future__ import annotations


class ConversationMemory:
    """In-memory, process-local multi-turn conversation store.

    Each entry is a ``{"role": ..., "content": ...}`` dict appended in order.
    All operations are keyed by ``thread_id`` (the session/thread identifier).
    """

    def __init__(self) -> None:
        self._store: dict[str, list[dict[str, str]]] = {}

    def append(self, thread_id: str, role: str, content: str) -> None:
        """Append a turn to the conversation for ``thread_id``."""
        self._store.setdefault(thread_id, []).append(
            {"role": role, "content": content}
        )

    def history(self, thread_id: str) -> list[dict[str, str]]:
        """Return the ordered turns for ``thread_id`` (empty list if none).

        Returns a shallow copy so callers cannot mutate the stored history in
        place.
        """
        return list(self._store.get(thread_id, []))

    def reset(self, thread_id: str) -> None:
        """Clear all stored turns for ``thread_id`` (no-op if absent)."""
        self._store.pop(thread_id, None)


# Module-level singleton — import this everywhere instead of constructing anew.
conversation_memory = ConversationMemory()


__all__ = ["ConversationMemory", "conversation_memory"]
