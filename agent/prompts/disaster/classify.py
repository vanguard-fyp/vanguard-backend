"""Prompt builder for disaster-type classification (Req 1.3).

The LLM is used for **reasoning only** — it picks exactly one disaster-type
name from the fixed label set below. The returned name is then mapped to a
``disaster_types.id`` UUID in deterministic code (see
``agent.nodes.incident.classify_type``); the model never resolves ids itself.
"""

from __future__ import annotations

__all__ = ["build_classify_prompt", "DISASTER_TYPE_NAMES"]

# The fixed set of disaster_types names (Req 1.3). The DB table is the source
# of truth for the id mapping; this tuple constrains the LLM's output space.
DISASTER_TYPE_NAMES: tuple[str, ...] = (
    "Flood",
    "Landslide",
    "Flash Flood",
    "Forest Fire",
    "Severe Storm",
    "Haze",
    "Earthquake",
    "Drought",
    "Other",
)

_CLASSIFY_PROMPT = (
    "You are a disaster classification assistant for an emergency response "
    "system. Classify the following incident report into exactly one of these "
    "disaster types: {types}.\n"
    "Choose the single best match. If none clearly applies, choose 'Other'.\n\n"
    "Incident report:\n{report}\n"
)


def build_classify_prompt(report_text: str) -> str:
    """Build the prompt asking the model for a single disaster-type name.

    Args:
        report_text: The free-text incident report body.

    Returns:
        A plain-text prompt constraining the model to the fixed label set.
    """
    return _CLASSIFY_PROMPT.format(
        types=", ".join(DISASTER_TYPE_NAMES),
        report=report_text,
    )
