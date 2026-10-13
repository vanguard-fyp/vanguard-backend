"""Prompt builder for emergency-call guidance (Req 7.1, 7.2).

The LLM is used for **reasoning text only** — it produces a small set of calm,
actionable guidance steps for a caller in distress. It performs no numeric work
and makes no decisions that commit any side effect; a human handover is always
available (Req 7.6). The caller's running dialogue is included so guidance stays
coherent across turns.
"""

from __future__ import annotations


def build_emergency_guidance_prompt(
    utterance: str,
    history: list[dict[str, str]],
) -> str:
    """Build the prompt asking the model for <= 3 actionable guidance steps.

    Args:
        utterance: The latest caller utterance for this turn.
        history: The ordered prior turns (``{"role", "content"}`` dicts) for
            conversational context.

    Returns:
        A plain-text prompt instructing the model to answer with at most three
        short, numbered, actionable steps.
    """
    transcript_lines: list[str] = []
    for turn in history:
        role = str(turn.get("role", "caller")).strip() or "caller"
        content = str(turn.get("content", "")).strip()
        if content:
            transcript_lines.append(f"{role}: {content}")
    transcript = "\n".join(transcript_lines) if transcript_lines else "(no prior turns)"

    return (
        "You are an AI emergency-call assistant helping a citizen in distress "
        "while a human responder is being located. Stay calm, clear, and "
        "reassuring.\n\n"
        "Respond with a MAXIMUM of 3 short, actionable safety steps the caller "
        "can take right now. One instruction per line. Do NOT invent facts, "
        "do NOT promise dispatch or arrival times, and keep each step under ~20 "
        "words. If the situation is life-threatening, make the first step the "
        "most urgent safety action.\n\n"
        f"Conversation so far:\n{transcript}\n\n"
        f"Latest caller message: {utterance}\n\n"
        "Return only the steps, one per line."
    )


__all__ = ["build_emergency_guidance_prompt"]
