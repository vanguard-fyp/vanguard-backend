"""Incident node 3: ``classify_type`` (LLM reasoning + code mapping).

The LLM classifies the report into one of the fixed ``disaster_types`` names;
the resulting name is then mapped to a ``disaster_types.id`` UUID by reading the
small, static ``disaster_types`` table via ``require_supabase()`` (Req 1.3).

If classification cannot be resolved to a known type (LLM failure/timeout, an
unknown name, or no matching DB row) the incident is left for human review:
``status='pending-review'``, ``disaster_type_id`` is left unset, and the input
is retained (Req 1.4, 1.14).

Importability (Req 1.14): the ``google-genai`` SDK and the LLM factory are
imported **lazily inside the function body**, and the Gemini call only happens
at runtime. Importing this module performs no network or credential access, so
the node is importable without an API key.
"""

from __future__ import annotations

from app.core.logger import logger
from agent.nodes.incident.validate import extract_report_text
from agent.prompts.disaster.classify import (
    DISASTER_TYPE_NAMES,
    build_classify_prompt,
)
from agent.state.incident_state import IncidentState

__all__ = ["classify_type", "DISASTER_TYPE_NAMES"]


def _canonical_name(name: object) -> str | None:
    """Return the canonical disaster-type name matching ``name`` or ``None``."""
    if not isinstance(name, str):
        return None
    needle = name.strip().lower()
    for canonical in DISASTER_TYPE_NAMES:
        if canonical.lower() == needle:
            return canonical
    return None


def _classify_with_llm(report_text: str) -> str | None:
    """Invoke the LLM to pick a disaster-type name; return it or ``None``.

    All LLM machinery is imported lazily here so the module imports without an
    API key. Any failure (timeout, API error, empty/unknown response) returns
    ``None`` so the caller can route the incident to pending-review.
    """
    try:
        from pydantic import BaseModel, Field  # local import, keep module light

        from agent.models.llm import generate_structured

        class _Classification(BaseModel):
            disaster_type: str = Field(min_length=1)

        prompt = build_classify_prompt(report_text)
        result = generate_structured(prompt, _Classification)
        return _canonical_name(getattr(result, "disaster_type", None))
    except Exception as exc:  # noqa: BLE001 — never leak LLM errors into the graph
        logger.warning("classify_type: LLM classification failed: %s", exc)
        return None


def _resolve_type_id(name: str) -> str | None:
    """Map a disaster-type ``name`` to its ``disaster_types.id`` UUID string.

    Reads the small static ``disaster_types`` table via ``require_supabase()``.
    Returns ``None`` on any DB failure or when no row matches the name.
    """
    try:
        from app.services.base import require_supabase

        client = require_supabase()
        resp = client.table("disaster_types").select("id, name").execute()
        rows = resp.data or []
    except Exception as exc:  # noqa: BLE001 — tool failures must not raise here
        logger.warning("classify_type: disaster_types lookup failed: %s", exc)
        return None

    needle = name.strip().lower()
    for row in rows:
        row_name = str(row.get("name") or "").strip().lower()
        if row_name == needle and row.get("id") is not None:
            return str(row["id"])
    logger.info("classify_type: no disaster_types row for name %r", name)
    return None


def classify_type(state: IncidentState) -> IncidentState:
    """Classify the disaster type and resolve it to a ``disaster_types.id``.

    Skips work if an upstream node already rejected the input. Uses the LLM to
    pick a canonical type name, then maps it to a DB id. If either step fails to
    resolve, the incident is routed to ``pending-review`` with the input kept and
    ``disaster_type_id`` left unset (Req 1.4).

    Args:
        state: Incident state carrying ``raw_input``.

    Returns:
        The same ``state`` with ``disaster_type_id`` set on success, or
        ``status='pending-review'`` on an unresolved type.
    """
    if state.get("status") in {"pending", "rejected"}:
        return state

    report_text = extract_report_text(state.get("raw_input"))

    name = _classify_with_llm(report_text)
    if name is None:
        state["disaster_type_id"] = None
        state["status"] = "pending-review"
        return state

    type_id = _resolve_type_id(name)
    if type_id is None:
        state["disaster_type_id"] = None
        state["status"] = "pending-review"
        return state

    state["disaster_type_id"] = type_id
    return state
