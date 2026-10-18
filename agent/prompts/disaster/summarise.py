"""Prompt builder for the incident summary (Req 1.15).

The LLM writes a concise, factual summary of the incident for responders from
the report text and the fields resolved by earlier nodes. It is a reasoning /
text task only — no numeric fields are produced here.
"""

from __future__ import annotations

from typing import Any

__all__ = ["build_summarise_prompt"]

_SUMMARISE_PROMPT = (
    "You are an incident summarisation assistant for an emergency response "
    "system. Write a concise, factual summary (2-4 sentences) of the incident "
    "below for responders. Do not invent details that are not supported by the "
    "report. Return the summary as 'summary'.\n\n"
    "Severity: {severity}\n"
    "Location: {location}\n"
    "Report:\n{report}\n"
)


def build_summarise_prompt(
    report_text: str,
    severity: str | None,
    location: dict[str, Any] | None,
) -> str:
    """Build the prompt asking the model for a short incident summary.

    Args:
        report_text: The free-text incident report body.
        severity: The derived severity label, if any.
        location: The resolved location dict (state/district/lat/lng), if any.

    Returns:
        A plain-text prompt. The model returns only a ``summary`` string.
    """
    return _SUMMARISE_PROMPT.format(
        severity=severity or "Unknown",
        location=location or "Unknown",
        report=report_text,
    )
