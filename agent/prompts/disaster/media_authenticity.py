"""Prompt builder for the media authenticity assessment (Req 1.8).

The LLM assesses the likelihood that media attached to a report is fabricated
or manipulated, returning a float in ``[0.0, 1.0]``. This authenticity score is
kept entirely separate from the integer ``confidence`` used by recommendations
(Req 1.8, 12.3). The builder only shapes the reasoning prompt — bounds and
clamping are enforced in code / the structured-output schema.
"""

from __future__ import annotations

__all__ = ["build_media_authenticity_prompt"]

_AUTHENTICITY_PROMPT = (
    "You are a media forensics assistant for an emergency response system. "
    "Assess the likelihood that the media attached to this incident report is "
    "fabricated or manipulated (e.g. staged, AI-generated, mismatched to the "
    "event, or recycled from an unrelated event).\n"
    "Return 'authenticity' as a float between 0.0 and 1.0, where 0.0 means "
    "clearly genuine and 1.0 means almost certainly fabricated.\n\n"
    "Report text:\n{report}\n\n"
    "Media references:\n{media}\n"
)


def build_media_authenticity_prompt(report_text: str, media_block: str) -> str:
    """Build the prompt asking the model for a 0.0-1.0 authenticity score.

    Args:
        report_text: The free-text incident report body.
        media_block: A short, readable block of flattened media references.

    Returns:
        A plain-text prompt. The model returns only an ``authenticity`` float.
    """
    return _AUTHENTICITY_PROMPT.format(report=report_text, media=media_block)
