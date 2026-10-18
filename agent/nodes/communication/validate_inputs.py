"""Communication node 1: ``validate_inputs`` (code, Req 5.6).

Gate for the advisory-drafting graph. The agent can only draft a usable public
advisory when it has, at minimum, a **severity** value and an **affected
district**; the disaster type and shelter information further ground the draft
but their absence is non-fatal.

When severity and/or district are missing, this node records each missing field
name in ``state['missing_fields']`` and flags the state so the downstream
``draft_advisory`` node produces **no publishable draft** and no write ever
occurs (Req 5.6). When both required fields are present, ``missing_fields`` is
left empty and drafting proceeds.

The required/optional inputs may be supplied either as top-level state keys
(``severity``, ``district``) or nested under the ``incident`` mapping; this node
resolves from either and normalises them back onto the state so later nodes have
a single place to read.
"""

from __future__ import annotations

from typing import Any

from app.core.logger import logger
from agent.state.communication_state import CommunicationState

# Fields that MUST be present for a draft to be produced (Req 5.6).
_REQUIRED_FIELDS = ("severity", "district")
# Fields that improve grounding but are not required.
_RECOMMENDED_FIELDS = ("disaster_type", "shelter_info")


def _first_non_empty(*values: Any) -> Any:
    """Return the first value that is neither ``None`` nor an empty string."""
    for value in values:
        if value is None:
            continue
        if isinstance(value, str) and not value.strip():
            continue
        return value
    return None


def _resolve_shelter_info(state: CommunicationState) -> Any:
    """Resolve shelter information from the state's ``shelters`` list or incident."""
    shelters = state.get("shelters")
    if shelters:
        return shelters
    incident = state.get("incident") or {}
    if isinstance(incident, dict):
        return _first_non_empty(incident.get("shelters"), incident.get("shelter_info"))
    return None


def validate_inputs(state: CommunicationState) -> CommunicationState:
    """Validate advisory inputs, recording any missing required field (Req 5.6).

    Args:
        state: Communication state carrying the advisory inputs, either as
            top-level keys or nested under ``incident``.

    Returns:
        The same ``state`` with ``severity`` and ``district`` normalised to
        top-level keys and ``missing_fields`` listing each absent required
        field. When ``missing_fields`` is non-empty the state is marked so no
        draft is produced.
    """
    incident = state.get("incident") or {}
    if not isinstance(incident, dict):
        incident = dict[str, Any]()

    severity = _first_non_empty(state.get("severity"), incident.get("severity"))
    district = _first_non_empty(state.get("district"), incident.get("district"))

    # Normalise the resolved required inputs back onto the state.
    state["severity"] = severity
    state["district"] = district

    missing: list[str] = []
    if _first_non_empty(severity) is None:
        missing.append("severity")
    if _first_non_empty(district) is None:
        missing.append("district")

    state["missing_fields"] = missing

    # Record (non-fatal) recommended-field gaps for observability only.
    disaster_type = _first_non_empty(
        state.get("disaster_type"),
        incident.get("disaster_type"),
        incident.get("type"),
        incident.get("hazard"),
    )
    shelter_info = _resolve_shelter_info(state)
    for name, value in (
        ("disaster_type", disaster_type),
        ("shelter_info", shelter_info),
    ):
        if value is None:
            logger.info(
                "communication.validate_inputs: recommended field '%s' absent; "
                "draft will proceed with reduced grounding.",
                name,
            )

    if missing:
        logger.info(
            "communication.validate_inputs: missing required field(s) %s; no "
            "draft will be produced (Req 5.6).",
            ", ".join(missing),
        )

    return state


__all__ = ["validate_inputs"]
