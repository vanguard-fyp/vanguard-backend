"""Call node 5: ``end_session`` (summary log, Req 7.5).

When an AI emergency-call session ends, this node writes a single summary record
via the existing logger containing the ``requester_id``, the final session
status, and the extracted ``{location, hazard_type}`` JSON. It is pure code —
no LLM or external calls — so it completes well within the required window.

The node is tolerant of partial state: a missing ``final_status`` defaults to
``completed`` and a missing/invalid ``extracted`` object is normalised to the
two-key null-equivalent shape before logging. It never raises into the graph.
"""

from __future__ import annotations

import json
from typing import Any

from app.core.logger import logger
from agent.state.call_state import CallState

_EXTRACTION_KEYS = ("location", "hazard_type")
_DEFAULT_FINAL_STATUS = "completed"


def _normalise_extracted(value: Any) -> dict[str, Any]:
    """Return a dict carrying both extraction keys (null-equivalent defaults)."""
    base: dict[str, Any] = dict(value) if isinstance(value, dict) else {}
    return {key: base.get(key) for key in _EXTRACTION_KEYS}


def end_session(state: CallState) -> CallState:
    """Write the end-of-session summary via the logger (Req 7.5).

    Args:
        state: Call state carrying ``requester_id``, ``final_status`` and the
            ``extracted`` object.

    Returns:
        The same ``state`` with ``final_status`` normalised.
    """
    requester_id = state.get("requester_id")
    final_status = str(state.get("final_status") or _DEFAULT_FINAL_STATUS)
    state["final_status"] = final_status
    extracted = _normalise_extracted(state.get("extracted"))

    try:
        extracted_json = json.dumps(extracted, default=str, sort_keys=True)
    except (TypeError, ValueError):
        extracted_json = str(extracted)

    logger.info(
        "call.end_session: AI emergency call ended | room=%s requester_id=%s "
        "final_status=%s extracted=%s",
        state.get("room_id") or state.get("thread_id") or "(unknown)",
        requester_id if requester_id is not None else "(unknown)",
        final_status,
        extracted_json,
    )
    return state


__all__ = ["end_session"]
