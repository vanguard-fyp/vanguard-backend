"""Public Communication Agent entry points (Req 5, 12.2).

Two public, synchronous entry functions:

* :func:`run_advisory_draft` runs the automatic draft graph
  (``validate_inputs -> draft_advisory -> mark_review``) and returns a validated
  :class:`~agent.models.schemas.AdvisoryDraftResult`. When the inputs are
  insufficient (missing severity and/or district) the result carries a populated
  ``missing_fields`` list and no publishable draft (Req 5.6).

* :func:`publish_advisory` is the separate, explicitly-invoked HIL-gated publish
  step. It never runs as part of drafting; it clears the central authority gate
  (:func:`agent.guardrails.authority.authorize`) and only then writes an active
  ``announcements`` row. Without a valid HIL approval + role it returns
  ``{"published": False, "error": "approval required"}`` and performs no write
  (Req 5.4, 5.5).

The draft graph is importable and runnable offline — ``draft_advisory`` lazily
imports the LLM and falls back to a deterministic draft, so no Gemini key or
network is required to produce a reviewable draft.
"""

from __future__ import annotations

import uuid
from typing import Any

from agent.graphs.communication_graph import build_communication_graph
from agent.guardrails.authority import HILApproval
from agent.models.schemas import AdvisoryDraftResult
from agent.nodes.communication.mark_review import REQUIRES_REVIEW_STATUS
from agent.nodes.communication.publish import publish
from agent.state.communication_state import CommunicationState

# Placeholder draft fields used only when inputs are insufficient (Req 5.6).
# AdvisoryDraftResult requires non-empty, bounded values for these fields, but a
# result with a non-empty ``missing_fields`` list is explicitly NOT publishable.
_NO_DRAFT_STATUS = "insufficient-input"
_PLACEHOLDER_TITLE = "No advisory drafted"
_PLACEHOLDER_BODY = "No advisory was drafted because required inputs are missing."


def _result_from_draft(
    draft: dict[str, Any] | None, missing_fields: list[str]
) -> AdvisoryDraftResult:
    """Map the final graph state onto a validated :class:`AdvisoryDraftResult`.

    When ``draft`` is ``None`` (insufficient inputs), a non-publishable result is
    returned that names each missing field; its draft fields are placeholders
    and its status is ``insufficient-input``.
    """
    if not draft:
        return AdvisoryDraftResult(
            title=_PLACEHOLDER_TITLE,
            category="Safety Announcement",
            severity="Low",
            target_scope="District",
            body=_PLACEHOLDER_BODY,
            status=_NO_DRAFT_STATUS,
            missing_fields=list(missing_fields),
        )

    return AdvisoryDraftResult(
        title=draft["title"],
        category=draft["category"],
        severity=draft["severity"],
        target_scope=draft["target_scope"],
        body=draft["body"],
        status=draft.get("status", REQUIRES_REVIEW_STATUS),
        missing_fields=[],
    )


def run_advisory_draft(
    incident: dict[str, Any],
    *,
    thread_id: str | None = None,
) -> AdvisoryDraftResult:
    """Run the advisory-draft graph and return a validated result.

    Args:
        incident: Incident context. Severity and the affected district may be
            supplied directly on this mapping (``severity``, ``district``) or
            nested elsewhere; the ``validate_inputs`` node resolves them.
        thread_id: Optional checkpoint thread id. A random id is generated when
            not supplied (drafting is stateless across runs, but the
            checkpointer requires a thread id).

    Returns:
        A validated :class:`AdvisoryDraftResult`. When required inputs are
        missing, ``missing_fields`` lists each absent field and the result is
        not publishable (Req 5.6); otherwise the draft is marked
        ``requires-human-review`` (Req 5.3).
    """
    resolved_thread_id = thread_id or str(uuid.uuid4())

    incident_dict: dict[str, Any] = dict(incident or {})

    initial: CommunicationState = {
        "thread_id": resolved_thread_id,
        "incident": incident_dict,
        "severity": incident_dict.get("severity"),
        "district": incident_dict.get("district"),
        "state": incident_dict.get("state"),
        "disaster_type": (
            incident_dict.get("disaster_type")
            or incident_dict.get("type")
            or incident_dict.get("hazard")
        ),
        "shelters": incident_dict.get("shelters") or [],
        "missing_fields": [],
    }

    graph = build_communication_graph()
    final: dict[str, Any] = graph.invoke(
        initial, config={"configurable": {"thread_id": resolved_thread_id}}
    )

    return _result_from_draft(
        final.get("draft"), list(final.get("missing_fields") or [])
    )


def publish_advisory(
    draft: AdvisoryDraftResult,
    *,
    user_role: str,
    approval: HILApproval | None,
    issued_by_user_id: str,
    thread_id: str | None = None,
    target: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Publish a reviewed advisory through the HIL-gated ``publish`` node.

    This is a separate, explicitly-invoked step (never part of the draft graph).
    The ``publish`` node runs the authority gate first; a write to
    ``announcements`` occurs **iff** a matching HIL approval and permitted role
    are present (Req 5.4, 5.5).

    Args:
        draft: The reviewed :class:`AdvisoryDraftResult` to publish.
        user_role: The operator's RBAC role string.
        approval: The recorded HIL approval for this publish, or ``None``.
        issued_by_user_id: The user id to record as the announcement issuer.
        thread_id: Optional thread id carried onto the state (observability).
        target: Optional explicit targeting overriding the draft's scope
            defaults (keys: ``target_state``, ``target_districts``, ``lat``,
            ``lng``, ``radius_km``, ``state``, ``district``).

    Returns:
        ``{"published": bool, "error": str | None, "announcement_id": str |
        None}``. On a denied publish ``published`` is ``False`` and ``error`` is
        ``"approval required"`` with no DB write.
    """
    state: CommunicationState = {
        "thread_id": thread_id or str(uuid.uuid4()),
        "issued_by_user_id": issued_by_user_id,
        "draft": {
            "title": draft.title,
            "category": draft.category,
            "severity": draft.severity,
            "target_scope": draft.target_scope,
            "body": draft.body,
            "status": draft.status,
        },
    }
    if target:
        for key in (
            "target_state",
            "target_districts",
            "lat",
            "lng",
            "radius_km",
            "state",
            "district",
        ):
            if key in target:
                state[key] = target[key]  # type: ignore[literal-required]

    result = publish(state, user_role=user_role, approval=approval)

    return {
        "published": bool(result.get("published", False)),
        "error": result.get("error"),
        "announcement_id": result.get("announcement_id"),
    }


__all__ = ["run_advisory_draft", "publish_advisory"]
