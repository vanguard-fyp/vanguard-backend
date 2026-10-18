"""Incident node 7: ``summarise`` (LLM reasoning).

The LLM generates a concise, factual summary of the incident from the report
text and the fields resolved by earlier nodes (disaster type hint, location,
severity). The summary is assembled into ``state['summary']`` (Req 1.15).

Importability (Req 1.14): the LLM factory is imported lazily inside the function
body and only invoked at runtime, so this module imports without an API key. On
LLM failure a deterministic fallback summary is assembled from the resolved
fields so a usable summary is always present.
"""

from __future__ import annotations

from typing import Any

from app.core.logger import logger
from agent.nodes.incident.validate import extract_report_text
from agent.prompts.disaster.summarise import build_summarise_prompt
from agent.state.incident_state import IncidentState

__all__ = ["summarise"]


def _fallback_summary(
    report_text: str, severity: str | None, location: dict[str, Any] | None
) -> str:
    """Deterministic summary used when the LLM is unavailable."""
    parts: list[str] = []
    if severity:
        parts.append(f"[{severity}]")
    place_bits = []
    if isinstance(location, dict):
        for key in ("district", "state"):
            value = location.get(key)
            if isinstance(value, str) and value.strip():
                place_bits.append(value.strip())
    if place_bits:
        parts.append("Location: " + ", ".join(place_bits) + ".")
    body = report_text.strip() or "No report text provided."
    parts.append(body)
    return " ".join(parts).strip()


def _summarise_with_llm(
    report_text: str, severity: str | None, location: dict[str, Any] | None
) -> str | None:
    """Invoke the LLM for a summary string; ``None`` on failure."""
    try:
        from pydantic import BaseModel, Field

        from agent.models.llm import generate_structured

        class _Summary(BaseModel):
            summary: str = Field(min_length=1)

        prompt = build_summarise_prompt(report_text, severity, location)
        result = generate_structured(prompt, _Summary)
        text = (getattr(result, "summary", "") or "").strip()
        return text or None
    except Exception as exc:  # noqa: BLE001 — never leak LLM errors into the graph
        logger.warning("summarise: LLM summarisation failed: %s", exc)
        return None


def summarise(state: IncidentState) -> IncidentState:
    """Generate and assemble the incident summary (Req 1.15).

    Skips work if an upstream node rejected the input. Uses the LLM for the
    summary text and falls back to a deterministic summary assembled from the
    resolved fields when the LLM is unavailable.

    Args:
        state: Incident state carrying ``raw_input`` and resolved fields.

    Returns:
        The same ``state`` with ``summary`` set to a non-empty string.
    """
    if state.get("status") in {"pending", "rejected"}:
        return state

    report_text = extract_report_text(state.get("raw_input"))
    severity = state.get("severity")
    location = state.get("location")

    summary = _summarise_with_llm(report_text, severity, location)
    if summary is None:
        summary = _fallback_summary(report_text, severity, location)

    state["summary"] = summary
    return state
