"""Prompts for the Incident Intelligence agent (reasoning-only text).

Each builder returns a plain-text prompt string. The LLM is used for reasoning
only — classification into a fixed label set, a free-text summary, and a media
authenticity assessment. All numeric decisions (priority score, severity bands,
coordinate validation) stay in deterministic code in the incident nodes.

Importing this package performs no network or credential access.
"""

from agent.prompts.disaster.classify import (
    DISASTER_TYPE_NAMES,
    build_classify_prompt,
)
from agent.prompts.disaster.media_authenticity import (
    build_media_authenticity_prompt,
)
from agent.prompts.disaster.summarise import build_summarise_prompt

__all__ = [
    "build_classify_prompt",
    "build_summarise_prompt",
    "build_media_authenticity_prompt",
    "DISASTER_TYPE_NAMES",
]
