"""Incident node 2: ``validate`` (deterministic, no LLM).

Runs the guardrail checks (:func:`agent.guardrails.safety.check_content_safety`)
on the raw report text before any reasoning node executes (Req 1.9, 14.1). On
failure the reason is recorded in ``state['errors']`` and the incident is marked
``status='rejected'`` so NO incident is created and no downstream LLM reasoning
runs (Req 1.9, 14.2).

Pure code: no network, no LLM. Fully importable/runnable without an API key.
"""

from __future__ import annotations

from agent.guardrails.safety import check_content_safety
from agent.state.incident_state import IncidentState

__all__ = ["validate", "extract_report_text"]


def extract_report_text(raw_input: object) -> str:
    """Best-effort extraction of the free-text report body from ``raw_input``.

    Looks at the common text-bearing keys in priority order and concatenates any
    found. Returns an empty string when no textual content is present, which the
    safety guardrail then rejects as implausible input.
    """
    if isinstance(raw_input, str):
        return raw_input
    if not isinstance(raw_input, dict):
        return ""

    parts: list[str] = []
    for key in ("text", "description", "message", "body", "content", "title"):
        value = raw_input.get(key)
        if isinstance(value, str) and value.strip():
            parts.append(value.strip())
    return "\n".join(parts)


def validate(state: IncidentState) -> IncidentState:
    """Validate the raw report text via the safety guardrail (Req 1.9).

    If an earlier node already rejected the input (``status='pending'`` or
    ``'rejected'``), this node leaves that decision intact and does nothing.

    On a safety failure, each reason is appended to ``state['errors']`` and the
    incident is marked ``status='rejected'`` so no incident is created and no
    reasoning node is invoked (Req 1.9, 14.2).

    Args:
        state: Incident state carrying ``raw_input``.

    Returns:
        The same ``state`` with any validation failure recorded.
    """
    errors: list[str] = list(state.get("errors") or [])

    # Respect an upstream rejection (e.g. an unrecognised source from collect).
    if state.get("status") in {"pending", "rejected"}:
        state["errors"] = errors
        return state

    text = extract_report_text(state.get("raw_input"))
    outcome = check_content_safety(text)

    if not outcome.safe:
        for reason in outcome.reasons:
            errors.append(f"validate: {reason}")
        state["errors"] = errors
        state["status"] = "rejected"
        return state

    state["errors"] = errors
    return state
