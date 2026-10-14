"""Call node 2: ``understand_turn`` (one LLM call per turn, Req 7.1-7.4).

Reads the caller's latest message with the conversation so far and fills:

* ``intent`` - ``find_place`` | ``handover`` | ``guidance`` | ``chat``
* ``need`` - which place the caller is looking for (``find_place`` only)
* ``extracted`` - ``{location, hazard_type}``; both keys always present, and a
  detail the caller did not repeat this turn keeps its earlier value (Req 7.4)
* ``reply`` - the spoken answer (for ``find_place`` the next node appends the
  real places)

One structured call does what used to take two (guidance + extraction), using
the fastest providers first, so a voice turn answers in a couple of seconds.

When no model answers, the turn still works: a small keyword check routes
place and human requests (so "nearest hospital" still finds hospitals) and the
reply says plainly that only basic help is available.
"""

from __future__ import annotations

from typing import Any

from app.core.logger import logger
from agent.state.call_state import CallState

_EXTRACTION_KEYS = ("location", "hazard_type")
_LLM_TIMEOUT_S = 10  # Gemini's minimum request deadline

_FALLBACK_GUIDANCE = (
    "I can only give basic help right now. If anyone is in danger, call 999, or 994 for fire. "
    "Move away from water, fire or slopes if it is safe to, and tell me where you are."
)

# Routing used only when no model answers. Order matters: the first match wins.
_NEED_WORDS: list[tuple[str, tuple[str, ...]]] = [
    ("medicine", ("pharmacy", "farmasi", "medicine", "ubat", "drugstore")),
    ("hospital", ("hospital",)),
    ("medical", ("clinic", "klinik", "doctor", "doktor")),
    ("police", ("police", "polis", "balai")),
    ("fire", ("fire station", "bomba")),
    ("shelter", ("shelter", "evacuat", "pusat pemindahan", "relief", "safe place", "where should i go", "where to go")),
]
_HUMAN_WORDS = ("human", "real person", "responder", "operator", "volunteer", "talk to someone", "manusia")


def _ensure_extracted(value: Any) -> dict[str, Any]:
    base = dict(value) if isinstance(value, dict) else {}
    return {key: base.get(key) for key in _EXTRACTION_KEYS}


def _blank_to_none(value: Any) -> Any:
    return None if isinstance(value, str) and not value.strip() else value


def _keyword_route(utterance: str) -> tuple[str, str | None]:
    text = utterance.lower()
    if any(w in text for w in _HUMAN_WORDS):
        return "handover", None
    for need, words in _NEED_WORDS:
        if any(w in text for w in words):
            return "find_place", need
    return "guidance", None


def understand_turn(state: CallState) -> CallState:
    """Fill ``intent``, ``need``, ``extracted`` and ``reply`` for this turn."""
    last_good = _ensure_extracted(state.get("extracted"))
    if state.get("active") is False:
        state["extracted"] = last_good
        state["reply"] = ""
        state["intent"] = "chat"
        return state

    utterance = str(state.get("utterance", "") or "").strip()
    history = list(state.get("utterances") or [])
    # receive_utterance already appended this turn; the prompt shows it separately.
    if history and history[-1].get("role") == "caller" and history[-1].get("content") == utterance:
        history = history[:-1]

    try:
        from agent.models.llm import generate_structured
        from agent.prompts.call.understand_turn import (
            CallTurnUnderstanding,
            build_understand_turn_prompt,
        )

        prompt = build_understand_turn_prompt(
            utterance, history, has_location=bool(state.get("origin"))
        )
        result = generate_structured(
            prompt, CallTurnUnderstanding, timeout=_LLM_TIMEOUT_S, retries=0, fast=True
        )
        state["intent"] = result.intent
        state["need"] = result.need or ("shelter" if result.intent == "find_place" else None)
        # For place requests only the safety tip is kept: place facts come from the data.
        state["reply"] = (
            (result.safety_tip or "").strip() if result.intent == "find_place" else result.reply.strip()
        )
        state["extracted"] = {
            "location": _blank_to_none(result.location) or last_good["location"],
            "hazard_type": _blank_to_none(result.hazard_type) or last_good["hazard_type"],
        }
        state["ai_answered"] = True
    except Exception as exc:  # noqa: BLE001 — a turn must always get an answer
        logger.warning("call.understand_turn: no model answered (%s); using basic routing.", exc)
        intent, need = _keyword_route(utterance)
        state["intent"] = intent
        state["need"] = need
        state["reply"] = (
            "Connecting you to a human responder now." if intent == "handover"
            else "" if intent == "find_place"
            else _FALLBACK_GUIDANCE
        )
        state["extracted"] = last_good
        state["ai_answered"] = False
    return state


__all__ = ["understand_turn"]
