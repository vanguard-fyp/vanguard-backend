"""Prompt + schema for emergency-call detail extraction (Req 7.3).

The LLM is used for **information extraction only** — it reads the caller's
message and pulls out the incident ``location`` and ``hazard_type`` when the
caller provides them. Both fields are always present in the structured output;
each is set to ``null`` when the corresponding detail was not provided
(null-equivalent, Req 7.3). No numeric work and no decisions happen here.
"""

from __future__ import annotations

from pydantic import BaseModel, Field


class CallDetailExtraction(BaseModel):
    """Structured extraction target for a single caller turn (Req 7.3).

    Both fields are optional and default to ``None`` so the model may legitimately
    report "not provided" for either one; the schema always carries both keys.
    """

    location: str | None = Field(
        default=None,
        description="Caller-provided location/place text, or null if none given.",
    )
    hazard_type: str | None = Field(
        default=None,
        description="Caller-provided hazard/disaster type, or null if none given.",
    )


def build_extract_details_prompt(
    utterance: str,
    history: list[dict[str, str]],
) -> str:
    """Build the prompt asking the model to extract {location, hazard_type}.

    Args:
        utterance: The latest caller utterance for this turn.
        history: The ordered prior turns for context (location/hazard may have
            been mentioned earlier in the call).

    Returns:
        A plain-text prompt instructing the model to return a JSON object with
        exactly the ``location`` and ``hazard_type`` fields, using ``null`` when
        a detail is absent.
    """
    transcript_lines: list[str] = []
    for turn in history:
        content = str(turn.get("content", "")).strip()
        if content:
            role = str(turn.get("role", "caller")).strip() or "caller"
            transcript_lines.append(f"{role}: {content}")
    transcript = "\n".join(transcript_lines) if transcript_lines else "(no prior turns)"

    return (
        "You are extracting structured incident details from an emergency call. "
        "From the conversation, identify the caller's LOCATION (place, address, "
        "landmark, or area) and the HAZARD TYPE (e.g. flood, fire, landslide, "
        "collapse, medical).\n\n"
        "Return a JSON object with exactly two fields: 'location' and "
        "'hazard_type'. Use null for any field the caller has NOT provided. Do "
        "NOT guess or fabricate; only report details actually stated.\n\n"
        f"Conversation so far:\n{transcript}\n\n"
        f"Latest caller message: {utterance}"
    )


__all__ = ["CallDetailExtraction", "build_extract_details_prompt"]
