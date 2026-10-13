"""Call node 2: ``generate_guidance`` (LLM text, Req 7.1, 7.2).

Produces up to **3** short, actionable guidance steps for the caller using the
dedicated emergency-call prompt (reasoning text only, Req 7.2). The LLM is
imported lazily inside the node so the module imports without a Gemini key or
network access (keeping the graph importable and testable offline).

Resilience (Req 7.1)
====================
On any LLM failure a deterministic fallback set of generic safety steps is used
so every turn still yields guidance and the node never raises into the graph.
The result is always clamped to at most 3 steps regardless of what the model
returns.

Short-circuit
=============
When ``state['active']`` is ``False`` (the guard in ``receive_utterance``
blocked this turn) the node sets empty guidance and returns without any LLM call.
"""

from __future__ import annotations

from app.core.logger import logger
from agent.state.call_state import CallState

_MAX_STEPS = 3

# Deterministic, generic emergency guidance used when the LLM is unavailable.
_FALLBACK_STEPS = [
    "Move to a safe location away from immediate danger if you can do so safely.",
    "Stay on the line; help is being arranged and a responder will be connected.",
    "Share your exact location and the type of emergency so responders can reach you.",
]


def _clamp_steps(steps: list[str]) -> list[str]:
    """Trim/strip to at most ``_MAX_STEPS`` non-empty steps (Req 7.2)."""
    cleaned = [s.strip() for s in steps if isinstance(s, str) and s.strip()]
    return cleaned[:_MAX_STEPS]


def _parse_steps(text: str) -> list[str]:
    """Split free-form model text into individual guidance steps.

    Accepts newline-separated output, stripping common list markers ("1.", "-",
    "*", "•") from the start of each line.
    """
    steps: list[str] = []
    for raw_line in (text or "").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        # Strip a leading ordered/unordered list marker.
        for marker in (".", ")"):
            head, sep, tail = line.partition(marker)
            if sep and head.strip().isdigit():
                line = tail.strip()
                break
        line = line.lstrip("-*•").strip()
        if line:
            steps.append(line)
    return steps


def generate_guidance(state: CallState) -> CallState:
    """Generate <= 3 actionable guidance steps for the caller (Req 7.1, 7.2).

    Args:
        state: Call state carrying the current ``utterance`` and ``utterances``
            transcript.

    Returns:
        The same ``state`` with ``steps`` set to at most 3 actionable steps
        (deterministic fallback steps on LLM failure).
    """
    if state.get("active") is False:
        state["steps"] = []
        return state

    utterance = str(state.get("utterance", "") or "").strip()
    history = list(state.get("utterances") or [])

    try:
        # Lazy import so this module imports without a Gemini key / network.
        from agent.models.llm import generate_text
        from agent.prompts.call.emergency_guidance import (
            build_emergency_guidance_prompt,
        )

        prompt = build_emergency_guidance_prompt(utterance, history)
        text = generate_text(prompt)
        steps = _clamp_steps(_parse_steps(text))
        if not steps:
            logger.warning(
                "call.generate_guidance: LLM returned no usable steps; using "
                "deterministic fallback."
            )
            steps = _clamp_steps(_FALLBACK_STEPS)
    except Exception as exc:  # noqa: BLE001 - degrade gracefully, never raise
        logger.warning(
            "call.generate_guidance: LLM guidance failed (%s); using "
            "deterministic fallback steps.",
            exc,
        )
        steps = _clamp_steps(_FALLBACK_STEPS)

    state["steps"] = steps
    return state


__all__ = ["generate_guidance"]
