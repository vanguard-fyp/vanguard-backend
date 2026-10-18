"""Communication node 2: ``draft_advisory`` (LLM NLG, Req 5.1, 5.2).

Generates the CAP-style advisory draft — a title, category, severity, target
scope and body — using the LLM for natural-language generation and
classification only (reasoning/NLG is explicitly allowed here; no numeric work
is delegated). The draft is produced within the LLM factory's configured
timeout.

No draft when inputs are insufficient (Req 5.6)
===============================================
If ``validate_inputs`` recorded any ``missing_fields``, this node produces **no
draft**: ``state['draft']`` is left ``None`` so nothing is publishable and no
write path is ever reachable.

LLM resilience
==============
The LLM is imported lazily inside the node so this module imports without a
Gemini API key (keeping the graph importable and testable offline). On any LLM
failure a deterministic fallback draft is composed in code so the pipeline
always yields a reviewable draft and never raises into the graph.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

from app.core.logger import logger
from agent.state.communication_state import CommunicationState

# Allowed enum values, kept in sync with AdvisoryDraftResult / announcements.
_CATEGORIES = ("Emergency Alert", "Evacuation Order", "Safety Announcement")
_Severity = Literal["Critical", "High", "Medium", "Low"]
_SEVERITIES: tuple[_Severity, ...] = ("Critical", "High", "Medium", "Low")
_SCOPES = ("State", "District", "Radius")

_TITLE_MAX = 120
_BODY_MAX = 2000


class _AdvisoryDraft(BaseModel):
    """Structured shape requested from the LLM (text/classification only)."""

    title: str = Field(min_length=1, max_length=_TITLE_MAX)
    category: Literal["Emergency Alert", "Evacuation Order", "Safety Announcement"]
    severity: Literal["Critical", "High", "Medium", "Low"]
    target_scope: Literal["State", "District", "Radius"]
    body: str = Field(min_length=1, max_length=_BODY_MAX)


def _clamp_text(value: str, limit: int) -> str:
    """Trim ``value`` to ``limit`` characters, preserving a non-empty string."""
    cleaned = (value or "").strip()
    if not cleaned:
        return cleaned
    return cleaned[:limit]


def _normalise_severity(raw: Any) -> _Severity:
    """Map an arbitrary severity string onto an allowed value (default Medium)."""
    text = str(raw or "").strip().lower()
    for allowed in _SEVERITIES:
        if text == allowed.lower():
            return allowed
    return "Medium"


def _fallback_draft(
    *,
    disaster_type: str | None,
    severity: _Severity,
    district: str,
    shelters: list[dict[str, Any]] | None,
) -> _AdvisoryDraft:
    """Compose a deterministic advisory draft when the LLM is unavailable.

    Always returns a schema-valid draft (bounded title/body, enum values) so the
    pipeline yields a reviewable draft even offline.
    """
    hazard = disaster_type or "hazard"
    title = _clamp_text(
        f"{severity} {hazard} advisory for {district}", _TITLE_MAX
    )
    shelter_line = ""
    if shelters:
        names = [
            str(s.get("name") or s.get("display_name") or "a designated shelter")
            for s in shelters[:3]
        ]
        shelter_line = (
            " Nearby shelters that may be available: " + ", ".join(names) + "."
        )
    body = _clamp_text(
        (
            f"A {severity.lower()} {hazard} situation has been reported affecting "
            f"{district}. Residents are advised to stay alert, follow instructions "
            f"from local authorities, and move to safety if directed."
            f"{shelter_line} This is a draft advisory pending human review."
        ),
        _BODY_MAX,
    )
    return _AdvisoryDraft(
        title=title or f"{hazard} advisory",
        category="Emergency Alert",
        severity=severity,
        target_scope="District",
        body=body or "Draft advisory pending human review.",
    )


def draft_advisory(state: CommunicationState) -> CommunicationState:
    """Draft the CAP-style advisory (LLM NLG) unless inputs are insufficient.

    Args:
        state: Communication state after ``validate_inputs``.

    Returns:
        The same ``state``. When ``missing_fields`` is non-empty, ``draft`` is
        left ``None`` (no publishable draft, Req 5.6). Otherwise ``draft`` holds
        a schema-valid advisory dict (``title``, ``category``, ``severity``,
        ``target_scope``, ``body``).
    """
    if state.get("missing_fields"):
        # Insufficient inputs — produce no draft (Req 5.6).
        state["draft"] = None
        return state

    severity = _normalise_severity(state.get("severity"))
    district = str(state.get("district") or "").strip() or "the affected area"

    incident = state.get("incident") or {}
    if not isinstance(incident, dict):
        incident = dict[str, Any]()
    disaster_type = (
        state.get("disaster_type")
        or incident.get("disaster_type")
        or incident.get("type")
        or incident.get("hazard")
    )
    affected_state = state.get("state") or incident.get("state")
    shelters = state.get("shelters") or []

    draft: _AdvisoryDraft
    model_used = "deterministic-fallback"
    try:
        # Lazy import so this module imports without a Gemini key / network.
        from agent.config.settings import agent_settings
        from agent.models.llm import generate_structured
        from agent.prompts.communication.cap_advisory import (
            build_cap_advisory_prompt,
        )

        prompt = build_cap_advisory_prompt(
            disaster_type=disaster_type,
            severity=severity,
            district=district,
            state=affected_state,
            shelters=shelters,
            incident=incident,
        )
        result = generate_structured(prompt, _AdvisoryDraft)
        if isinstance(result, _AdvisoryDraft):
            draft = result
            model_used = agent_settings.GEMINI_MODEL_DEFAULT
        else:  # pragma: no cover - defensive; factory validates to the schema
            logger.warning(
                "communication.draft_advisory: unexpected LLM result type; "
                "using deterministic fallback."
            )
            draft = _fallback_draft(
                disaster_type=disaster_type,
                severity=severity,
                district=district,
                shelters=shelters,
            )
    except Exception as exc:  # noqa: BLE001 - degrade gracefully, never raise
        logger.warning(
            "communication.draft_advisory: LLM draft failed (%s); using "
            "deterministic fallback draft.",
            exc,
        )
        draft = _fallback_draft(
            disaster_type=disaster_type,
            severity=severity,
            district=district,
            shelters=shelters,
        )

    # Keep the draft severity aligned with the validated input severity.
    draft_dict = draft.model_dump()
    draft_dict["severity"] = severity
    state["draft"] = draft_dict
    state["model_used"] = model_used
    return state


__all__ = ["draft_advisory"]
