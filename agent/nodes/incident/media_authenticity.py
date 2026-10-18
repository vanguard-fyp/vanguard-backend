"""Incident node 6: ``media_authenticity`` (LLM reasoning).

If the report carries media (image/video references in ``raw_input``), the LLM
produces a float authenticity score in ``[0.0, 1.0]`` expressing the likelihood
the media is fabricated/manipulated (Req 1.8). The value is written to
``state['media_authenticity']``. When no media is present the field is left
``None``.

This score is kept entirely separate from the integer ``confidence`` used by
recommendations (Req 1.8, 12.3).

Importability (Req 1.14): the LLM factory is imported lazily inside the function
body and only invoked at runtime, so this module imports without an API key.
"""

from __future__ import annotations

from typing import Any

from app.core.logger import logger
from agent.prompts.disaster.media_authenticity import (
    build_media_authenticity_prompt,
)
from agent.state.incident_state import IncidentState

__all__ = ["media_authenticity", "has_media"]

# Keys in raw_input that may carry media references.
_MEDIA_KEYS: tuple[str, ...] = (
    "media",
    "media_urls",
    "images",
    "image_urls",
    "photos",
    "videos",
    "video_urls",
    "attachments",
)

def has_media(raw_input: object) -> bool:
    """Return ``True`` when ``raw_input`` references any media content."""
    if not isinstance(raw_input, dict):
        return False
    for key in _MEDIA_KEYS:
        value = raw_input.get(key)
        if isinstance(value, (list, tuple)) and len(value) > 0:
            return True
        if isinstance(value, str) and value.strip():
            return True
        if isinstance(value, dict) and value:
            return True
    return False


def _collect_media_refs(raw_input: dict[str, Any]) -> str:
    """Flatten media references into a short, readable block for the prompt."""
    refs: list[str] = []
    for key in _MEDIA_KEYS:
        value = raw_input.get(key)
        if isinstance(value, (list, tuple)):
            refs.extend(str(item) for item in value if item)
        elif isinstance(value, str) and value.strip():
            refs.append(value.strip())
        elif isinstance(value, dict) and value:
            refs.append(str(value))
    return "\n".join(refs) if refs else "(no explicit references provided)"


def _score_with_llm(report_text: str, media_block: str) -> float | None:
    """Invoke the LLM for a 0.0-1.0 authenticity score; ``None`` on failure."""
    try:
        from pydantic import BaseModel, Field

        from agent.models.llm import generate_structured

        class _Authenticity(BaseModel):
            authenticity: float = Field(ge=0.0, le=1.0)

        prompt = build_media_authenticity_prompt(report_text, media_block)
        result = generate_structured(prompt, _Authenticity)
        value = float(result.authenticity)
        # Defensive clamp — the schema already bounds it, but keep runtime honest.
        return min(1.0, max(0.0, value))
    except Exception as exc:  # noqa: BLE001 — never leak LLM errors into the graph
        logger.warning("media_authenticity: LLM scoring failed: %s", exc)
        return None


def media_authenticity(state: IncidentState) -> IncidentState:
    """Score media authenticity when media is present (Req 1.8).

    Skips work if an upstream node rejected the input or when no media is
    attached (leaving ``media_authenticity`` as ``None``). On LLM failure the
    field is left ``None`` so a missing score is never mistaken for "genuine".

    Args:
        state: Incident state carrying ``raw_input``.

    Returns:
        The same ``state`` with ``media_authenticity`` set to a float in
        ``[0.0, 1.0]`` when media is present and scored, else ``None``.
    """
    if state.get("status") in {"pending", "rejected"}:
        return state

    raw_input = state.get("raw_input")
    if not has_media(raw_input):
        state["media_authenticity"] = None
        return state

    assert isinstance(raw_input, dict)  # guaranteed by has_media
    from agent.nodes.incident.validate import extract_report_text

    report_text = extract_report_text(raw_input)
    media_block = _collect_media_refs(raw_input)

    state["media_authenticity"] = _score_with_llm(report_text, media_block)
    return state
