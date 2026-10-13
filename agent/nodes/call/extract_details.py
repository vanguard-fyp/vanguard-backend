"""Call node 3: ``extract_details`` (LLM extraction + code, Req 7.3, 7.4).

Extracts an incident ``{location, hazard_type}`` object from the caller's
dialogue using the LLM in structured/JSON mode (information extraction only,
Req 7.3). Both keys are ALWAYS present in ``state['extracted']``; each is set to
a null-equivalent (``None``) value when the caller has not provided that detail.

Failure handling (Req 7.4)
==========================
If extraction fails or the model output cannot be parsed, the node RETAINS the
last successfully extracted object (the ``extracted`` already on the state, or a
fresh ``{location: None, hazard_type: None}`` if none exists yet), continues the
session, and logs an error via the existing logger. It never raises into the
graph.

The LLM is imported lazily inside the node so the module imports without a
Gemini key or network access.

Short-circuit
=============
When ``state['active']`` is ``False`` the node still guarantees the
``extracted`` object exists with both keys, but performs no LLM call.
"""

from __future__ import annotations

from typing import Any

from app.core.logger import logger
from agent.state.call_state import CallState

_EXTRACTION_KEYS = ("location", "hazard_type")


def _ensure_extracted(value: Any) -> dict[str, Any]:
    """Return a dict that always carries both extraction keys (Req 7.3).

    Missing keys are filled with ``None`` (null-equivalent). A non-dict input is
    replaced with a fresh null object.
    """
    base: dict[str, Any] = dict(value) if isinstance(value, dict) else {}
    for key in _EXTRACTION_KEYS:
        base.setdefault(key, None)
    # Keep only the two contracted keys so the shape is stable.
    return {key: base.get(key) for key in _EXTRACTION_KEYS}


def _blank_to_none(value: Any) -> Any:
    """Normalise empty strings to ``None`` so absence is consistent."""
    if isinstance(value, str) and not value.strip():
        return None
    return value


def extract_details(state: CallState) -> CallState:
    """Extract ``{location, hazard_type}`` into ``state['extracted']`` (Req 7.3).

    Args:
        state: Call state carrying the current ``utterance``, ``utterances`` and
            any previously ``extracted`` object.

    Returns:
        The same ``state`` with ``extracted`` always containing both keys. On
        extraction failure the last good object is retained (Req 7.4).
    """
    # The last good object (or a fresh null object) — always both keys present.
    last_good = _ensure_extracted(state.get("extracted"))

    if state.get("active") is False:
        state["extracted"] = last_good
        return state

    utterance = str(state.get("utterance", "") or "").strip()
    history = list(state.get("utterances") or [])

    try:
        # Lazy import so this module imports without a Gemini key / network.
        from agent.models.llm import generate_structured
        from agent.prompts.call.extract_details import (
            CallDetailExtraction,
            build_extract_details_prompt,
        )

        prompt = build_extract_details_prompt(utterance, history)
        result = generate_structured(prompt, CallDetailExtraction)
        if not isinstance(result, CallDetailExtraction):
            raise ValueError("structured extraction returned an unexpected type")

        extracted = {
            "location": _blank_to_none(result.location),
            "hazard_type": _blank_to_none(result.hazard_type),
        }
        state["extracted"] = _ensure_extracted(extracted)
        return state
    except Exception as exc:  # noqa: BLE001 - degrade gracefully, never raise
        # Req 7.4: retain last good JSON, continue session, log the error.
        logger.error(
            "call.extract_details: extraction failed (%s); retaining last good "
            "extracted object for room %s.",
            exc,
            state.get("room_id") or state.get("thread_id") or "(unknown)",
        )
        state["extracted"] = last_good
        return state


__all__ = ["extract_details"]
