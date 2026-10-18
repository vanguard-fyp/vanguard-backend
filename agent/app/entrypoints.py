"""FastAPI-facing façade over the agent layer (Req 12.1, 14.1, 17.1).

This module is the **stable boundary** the FastAPI routers under ``app/api/``
call into. It is deliberately thin: each function accepts plain Python values
(dicts, strings) plus any user / role context the router resolved from the JWT,
runs the input-validation guardrail *before* reasoning where a request schema
applies (Req 14.1), delegates to the matching agent / workflow entry function,
and returns the validated Pydantic result.

Design contract
===============
* **No FastAPI imports.** The agent layer stays a standalone, importable,
  unit-/property-testable package (design §Overview, Req 17.1). The router owns
  all HTTP, JWT and RBAC *extraction*; this façade only *receives* the resolved
  ``user`` / ``user_role`` and threads them through to the places that need them
  (notably the HIL-gated :func:`publish_advisory`).
* **Guardrail first (Req 14.1 / 14.2).** For every entry point whose caller
  hands over a raw request payload, we validate it against a request schema via
  :func:`agent.guardrails.validation.validate_input` before touching any agent.
  On failure we return a structured error dict (:func:`_validation_error`) and
  **do not** invoke the agent's reasoning steps (Req 14.2).
* **Validated results out (Req 12.1).** On the happy path we return exactly what
  the agent entry function returns — a validated Pydantic model (or, for the
  supervisor workflow, the structured dict it already assembles).

Request schemas
===============
``agent/models/schemas.py`` defines the agent *output* schemas. The lightweight
*request* schemas needed for the pre-reasoning gate are defined here, next to
the façade that enforces them, so the agent graphs stay unaware of transport
concerns. They are intentionally permissive about optional fields (the agent
graphs default/normalise most inputs) while rejecting the shapes an agent cannot
act on at all (e.g. an incident report with no textual content, a resource
request with no resource type).
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field, model_validator

from agent.agents.call_agent import end_call as _end_call
from agent.agents.call_agent import handle_call_turn as _handle_call_turn
from agent.agents.call_agent import request_handover as _request_handover
from agent.agents.communication_agent import publish_advisory as _publish_advisory
from agent.agents.communication_agent import run_advisory_draft as _run_advisory_draft
from agent.agents.evacuation_agent import run_evacuation_route as _run_evacuation_route
from agent.agents.incident_agent import run_incident_intelligence as _run_incident
from agent.agents.incident_agent import run_scoped_insights as _run_scoped_insights
from agent.agents.rescue_agent import run_rescue as _run_rescue
from agent.agents.resource_agent import run_resource_allocation as _run_resource
from agent.agents.risk_agent import run_risk_assessment as _run_risk
from agent.guardrails.authority import HILApproval
from agent.guardrails.validation import ValidationOutcome, validate_input
from agent.models.schemas import (
    AdvisoryDraftResult,
    EmergencyCallTurnResult,
    EvacuationRouteResult,
    IncidentIntelligenceResult,
    RescueRecommendationResult,
    ResourceAllocationResult,
    RiskAssessmentResult,
)
from agent.workflows.full_response import run_full_response as _run_full_response

__all__ = [
    "run_incident_intelligence",
    "run_scoped_insights",
    "run_risk_assessment",
    "run_rescue",
    "run_resource_allocation",
    "run_advisory_draft",
    "publish_advisory",
    "run_evacuation_route",
    "handle_call_turn",
    "request_handover",
    "end_call",
    "run_full_response",
    # Request schemas (exported for router typing / OpenAPI reuse).
    "IncidentIntelligenceRequest",
    "RiskAssessmentRequest",
    "RescueRequest",
    "ResourceAllocationRequest",
    "AdvisoryDraftRequest",
    "EvacuationRouteRequest",
    "FullResponseRequest",
]


# ---------------------------------------------------------------------------
# Structured validation-error shape (Req 14.2)
# ---------------------------------------------------------------------------
def _validation_error(outcome: ValidationOutcome) -> dict[str, Any]:
    """Build the structured error dict returned when a guardrail rejects input.

    The agent is **not** invoked when this is returned (Req 14.2). The shape is
    stable so routers can map it onto an HTTP 422 without inspecting agent
    internals.
    """
    return {"ok": False, "error": "validation_failed", "details": list(outcome.errors)}


# ---------------------------------------------------------------------------
# Request schemas — the pre-reasoning input gate (Req 14.1)
# ---------------------------------------------------------------------------
class IncidentIntelligenceRequest(BaseModel):
    """Raw incident-report payload for :func:`run_incident_intelligence`.

    Requires some textual content to reason over; everything else is optional
    and normalised downstream by the intake graph.
    """

    model_config = {"extra": "allow"}

    source: str | None = None
    text: str | None = None
    description: str | None = None
    title: str | None = None

    @model_validator(mode="after")
    def _require_content(self) -> IncidentIntelligenceRequest:
        has_content = any(
            (field or "").strip()
            for field in (self.text, self.description, self.title)
        )
        if not has_content:
            raise ValueError("one of 'text', 'description' or 'title' is required")
        return self


class RiskAssessmentRequest(BaseModel):
    """Scoring inputs for :func:`run_risk_assessment`.

    All seven inputs are optional here — the risk graph defaults any that are
    missing or out of range and records each substitution — so the gate only
    rejects a payload that is not a mapping at all.
    """

    model_config = {"extra": "allow"}


class RescueRequest(BaseModel):
    """Incident payload for :func:`run_rescue`.

    Coordinates may be absent/invalid (the agent returns a structured
    coordinate-error result for that, Req 3.7), so the gate only enforces a
    well-formed object.
    """

    model_config = {"extra": "allow"}


class ResourceAllocationRequest(BaseModel):
    """Resource request payload for :func:`run_resource_allocation`.

    A resource type must be identified for the pipeline to act; quantity and
    urgency are optional and normalised by the resource graph.
    """

    model_config = {"extra": "allow"}

    resource_type_id: str = Field(min_length=1)
    quantity_requested: int | None = Field(default=None, ge=0)
    urgency: str | None = None
    incident_id: str | None = None


class AdvisoryDraftRequest(BaseModel):
    """Incident context for :func:`run_advisory_draft`.

    Severity / district may be missing (the agent returns a non-publishable
    result naming the missing fields, Req 5.6), so the gate only enforces a
    well-formed object.
    """

    model_config = {"extra": "allow"}


class EvacuationRouteRequest(BaseModel):
    """Origin payload for :func:`run_evacuation_route`.

    ``lat``/``lng`` are optional at the gate; an invalid/missing origin yields a
    structured error result from the agent (Req 6.2).
    """

    model_config = {"extra": "allow"}

    lat: float | None = None
    lng: float | None = None


class FullResponseRequest(BaseModel):
    """Verified-incident payload for :func:`run_full_response`."""

    model_config = {"extra": "allow"}


# ---------------------------------------------------------------------------
# Façade entry functions
# ---------------------------------------------------------------------------
def run_incident_intelligence(
    payload: dict[str, Any],
    *,
    user: dict[str, Any] | None = None,
    thread_id: str | None = None,
) -> IncidentIntelligenceResult | dict[str, Any]:
    """Validate then run the Incident Intelligence Agent (Req 1, 14.1).

    Args:
        payload: Raw incident-report payload (source, text/description, optional
            title / location / media / incident_id for updates).
        user: Optional acting user resolved by the router; snapshotted into the
            audit log by the agent's persist node.
        thread_id: Optional checkpoint thread id.

    Returns:
        A validated :class:`IncidentIntelligenceResult`, or a structured
        validation-error dict when the pre-reasoning gate rejects ``payload``
        (the agent is not invoked, Req 14.2).
    """
    outcome = validate_input(IncidentIntelligenceRequest, dict(payload or {}))
    if not outcome.ok:
        return _validation_error(outcome)
    return _run_incident(dict(payload or {}), user=user, thread_id=thread_id)


def run_scoped_insights(
    incidents: list[dict[str, Any]],
    scope: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Pre-filter incidents to Scoped_Insights before any LLM call (Req 1.13).

    This is a pure-code filter with no request schema to validate; it delegates
    straight to the agent. Returns the qualifying incidents in input order.
    """
    return _run_scoped_insights(incidents, scope)


def run_risk_assessment(
    scoring_inputs: dict[str, Any],
    *,
    incident_id: str | None = None,
    thread_id: str | None = None,
) -> RiskAssessmentResult | dict[str, Any]:
    """Validate then run the Risk Assessment Agent (Req 2, 14.1).

    Returns a validated :class:`RiskAssessmentResult`, or a structured
    validation-error dict when the gate rejects ``scoring_inputs``.
    """
    outcome = validate_input(RiskAssessmentRequest, dict(scoring_inputs or {}))
    if not outcome.ok:
        return _validation_error(outcome)
    return _run_risk(
        dict(scoring_inputs or {}), incident_id=incident_id, thread_id=thread_id
    )


def run_rescue(
    incident: dict[str, Any],
    *,
    thread_id: str | None = None,
) -> RescueRecommendationResult | dict[str, Any]:
    """Validate then run the Rescue Coordination Agent (Req 3, 14.1).

    Returns a validated :class:`RescueRecommendationResult`, or a structured
    validation-error dict when the gate rejects ``incident``.
    """
    outcome = validate_input(RescueRequest, dict(incident or {}))
    if not outcome.ok:
        return _validation_error(outcome)
    return _run_rescue(dict(incident or {}), thread_id=thread_id)


def run_resource_allocation(
    request: dict[str, Any],
    *,
    thread_id: str | None = None,
) -> ResourceAllocationResult | dict[str, Any]:
    """Validate then run the Resource Management Agent (Req 4, 14.1).

    Returns a validated :class:`ResourceAllocationResult`, or a structured
    validation-error dict when the gate rejects ``request``.
    """
    outcome = validate_input(ResourceAllocationRequest, dict(request or {}))
    if not outcome.ok:
        return _validation_error(outcome)
    return _run_resource(dict(request or {}), thread_id=thread_id)


def run_advisory_draft(
    incident: dict[str, Any],
    *,
    thread_id: str | None = None,
) -> AdvisoryDraftResult | dict[str, Any]:
    """Validate then run the Public Communication draft step (Req 5, 14.1).

    This only drafts (never publishes); publishing is the separate HIL-gated
    :func:`publish_advisory`. Returns a validated :class:`AdvisoryDraftResult`,
    or a structured validation-error dict when the gate rejects ``incident``.
    """
    outcome = validate_input(AdvisoryDraftRequest, dict(incident or {}))
    if not outcome.ok:
        return _validation_error(outcome)
    return _run_advisory_draft(dict(incident or {}), thread_id=thread_id)


def publish_advisory(
    draft: AdvisoryDraftResult,
    *,
    user_role: str,
    approval: HILApproval | None,
    issued_by_user_id: str,
    thread_id: str | None = None,
    target: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Publish a reviewed advisory through the HIL + RBAC authority gate (Req 5, 14.3).

    This is the explicitly-invoked publish step — never part of drafting. The
    router passes the operator's resolved ``user_role`` and the recorded
    ``approval`` straight through; the agent's authority guardrail enforces both
    gates and only writes an ``announcements`` row when both pass.

    Returns ``{"published": bool, "error": str | None, "announcement_id": str |
    None}``; a denied publish has ``published=False`` and performs no write.
    """
    return _publish_advisory(
        draft,
        user_role=user_role,
        approval=approval,
        issued_by_user_id=issued_by_user_id,
        thread_id=thread_id,
        target=target,
    )


def run_evacuation_route(
    origin: dict[str, Any],
    *,
    area: str | None = None,
    query: str | None = None,
    incident_id: str | None = None,
    thread_id: str | None = None,
    persist: bool = True,
    need: str = "shelter",
) -> EvacuationRouteResult | dict[str, Any]:
    """Validate then run the AI Evacuation Route Agent (Req 6, 14.1).

    Returns a validated :class:`EvacuationRouteResult`, or a structured
    validation-error dict when the gate rejects ``origin``.
    """
    outcome = validate_input(EvacuationRouteRequest, dict(origin or {}))
    if not outcome.ok:
        return _validation_error(outcome)
    return _run_evacuation_route(
        dict(origin or {}),
        area=area,
        query=query,
        incident_id=incident_id,
        thread_id=thread_id,
        persist=persist,
        need=need,
    )


def handle_call_turn(
    room_id: str,
    utterance: str,
    *,
    is_ai: bool = True,
    thread_id: str | None = None,
    origin: dict[str, Any] | None = None,
) -> EmergencyCallTurnResult:
    """Run one AI emergency-call turn (Req 7).

    The inputs are plain scalars rather than a request payload, so there is no
    request schema to gate here; the per-turn graph normalises them. ``origin``
    is the caller's GPS position ``{"lat", "lng"}`` for nearby-place questions.
    Returns a validated :class:`EmergencyCallTurnResult`.
    """
    return _handle_call_turn(room_id, utterance, is_ai=is_ai, thread_id=thread_id, origin=origin)


def request_handover(
    room_id: str,
    *,
    requester_id: str | None = None,
    extracted: dict[str, Any] | None = None,
    thread_id: str | None = None,
) -> EmergencyCallTurnResult:
    """Request human handover for an AI call room (Req 7.6, 7.7).

    Delegates to the agent, which emits the handover signal and flips
    ``voice_rooms.is_ai``. Returns a validated :class:`EmergencyCallTurnResult`.
    """
    return _request_handover(
        room_id,
        requester_id=requester_id,
        extracted=extracted,
        thread_id=thread_id,
    )


def end_call(
    room_id: str,
    *,
    requester_id: str | None = None,
    final_status: str = "completed",
    extracted: dict[str, Any] | None = None,
    thread_id: str | None = None,
) -> EmergencyCallTurnResult:
    """End an AI emergency-call session and write its summary (Req 7.5).

    Returns a validated :class:`EmergencyCallTurnResult` carrying the final
    extracted ``{location, hazard_type}`` object.
    """
    return _end_call(
        room_id,
        requester_id=requester_id,
        final_status=final_status,
        extracted=extracted,
        thread_id=thread_id,
    )


def run_full_response(
    incident: dict[str, Any],
    *,
    thread_id: str | None = None,
) -> dict[str, Any]:
    """Validate then run the full-response supervisor workflow (Req 8, 14.1).

    Sequences a Verified incident through Risk Assessment and the fan-out to
    Rescue / optional Resource / optional Communication, stopping at the HIL
    boundary. Returns the structured aggregation dict (``risk``, ``rescue``,
    ``resource``, ``advisory``), or a structured validation-error dict when the
    gate rejects ``incident``.
    """
    outcome = validate_input(FullResponseRequest, dict(incident or {}))
    if not outcome.ok:
        return _validation_error(outcome)
    return _run_full_response(dict(incident or {}), thread_id=thread_id)
