"""FastAPI routers for the agent AI system (Req 12.1, 14.4).

This router is the HTTP boundary for the agent layer. It owns all transport,
JWT authentication and RBAC/user extraction, then delegates to the stable
``agent.app`` façade. No agent-graph internals are imported here beyond the
façade entry functions and the authority value objects needed to build a
human-in-the-loop (HIL) approval for the single gated endpoint
(``POST /agents/communication/publish``).

Each endpoint:
* depends on :func:`app.core.security.get_current_user` (so every call is
  authenticated and the resolved user dict is available), and
* passes plain Python values into the façade, returning the façade result
  directly. The façade returns either a validated Pydantic model (serialised by
  FastAPI) or a structured validation-error dict ``{"ok": False, ...}`` which is
  returned as-is.
"""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from agent.app import (
    end_call,
    handle_call_turn,
    publish_advisory,
    request_handover,
    run_advisory_draft,
    run_evacuation_route,
    run_full_response,
    run_incident_intelligence,
    run_rescue,
    run_resource_allocation,
    run_risk_assessment,
    run_scoped_insights,
)
from agent.guardrails.authority import HILApproval, SideEffectAction
from agent.models.schemas import (
    AdvisoryDraftResult,
    EmergencyCallTurnResult,
    EvacuationRouteResult,
    IncidentIntelligenceResult,
    RescueRecommendationResult,
    ResourceAllocationResult,
    RiskAssessmentResult,
)
from app.core.security import get_current_user

router = APIRouter(prefix="/agents", tags=["AI Agents"])


# ---------------------------------------------------------------------------
# Request body models
# ---------------------------------------------------------------------------
class IncidentAnalyzeRequest(BaseModel):
    """Raw incident-report payload for the Incident Intelligence Agent."""

    model_config = {"extra": "allow"}

    payload: dict[str, Any] = Field(
        default_factory=dict,
        description="Raw incident-report payload (source, text/description, title, location, media, incident_id).",
    )


class ScopedInsightsRequest(BaseModel):
    """Incidents + optional scope for the pre-LLM Scoped_Insights filter."""

    incidents: list[dict[str, Any]] = Field(default_factory=list)
    scope: dict[str, Any] | None = None


class RiskAssessRequest(BaseModel):
    """Scoring inputs for the Risk Assessment Agent."""

    scoring_inputs: dict[str, Any] = Field(default_factory=dict)
    incident_id: str | None = None


class RescueRecommendRequest(BaseModel):
    """Incident payload for the Rescue Coordination Agent."""

    incident: dict[str, Any] = Field(default_factory=dict)


class ResourceAllocateRequest(BaseModel):
    """Resource request payload for the Resource Management Agent."""

    request: dict[str, Any] = Field(default_factory=dict)


class CommunicationDraftRequest(BaseModel):
    """Incident context for the Public Communication draft step."""

    incident: dict[str, Any] = Field(default_factory=dict)


class CommunicationPublishRequest(BaseModel):
    """Reviewed advisory + HIL approval context for the gated publish step.

    The router builds the :class:`HILApproval` from the request body combined
    with the acting user (approver id/role resolved from the JWT), so the client
    only records the human decision (that an approval was made, plus an optional
    note); it cannot forge the approver identity.
    """

    draft: AdvisoryDraftResult
    approved: bool = Field(
        default=False,
        description="Whether a human reviewer approved publishing this advisory.",
    )
    note: str | None = None
    target: dict[str, Any] | None = None


class EvacuationRouteRequestBody(BaseModel):
    """Origin + optional context for the AI Evacuation Route Agent."""

    origin: dict[str, Any] = Field(default_factory=dict)
    area: str | None = None
    query: str | None = None
    incident_id: str | None = None
    need: Literal["shelter", "medical", "medicine"] = Field(
        default="shelter",
        description="What the citizen needs: a safe place to stay, medical help, or medicine / first aid.",
    )
    persist: bool = Field(
        default=True,
        description="Save the route to the shared evacuation_routes layer. Mobile "
        "citizens send false for their personal 'best shelter for me' request.",
    )


class CallTurnRequest(BaseModel):
    """A single utterance for the AI Emergency Call Agent."""

    utterance: str
    is_ai: bool = True
    thread_id: str | None = Field(
        default=None,
        description="Conversation id when it differs from the room (a caller resuming an earlier AI conversation in a new room).",
    )
    lat: float | None = Field(default=None, ge=-90, le=90, description="Caller's GPS latitude, for nearby places.")
    lng: float | None = Field(default=None, ge=-180, le=180, description="Caller's GPS longitude, for nearby places.")


class CallHandoverRequest(BaseModel):
    """Human-handover request for an AI call room."""

    requester_id: str | None = None
    extracted: dict[str, Any] | None = None
    thread_id: str | None = None


class CallEndRequest(BaseModel):
    """End-of-call request for an AI call room."""

    requester_id: str | None = None
    final_status: str = "completed"
    extracted: dict[str, Any] | None = None
    thread_id: str | None = None


class FullResponseRequestBody(BaseModel):
    """Verified-incident payload for the full-response supervisor workflow."""

    incident: dict[str, Any] = Field(default_factory=dict)


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------
@router.post("/incidents/analyze")
def analyze_incident(
    body: IncidentAnalyzeRequest,
    current_user: dict[str, Any] = Depends(get_current_user),
) -> IncidentIntelligenceResult | dict[str, Any]:
    """Run the Incident Intelligence Agent over a raw incident report (Req 1)."""
    return run_incident_intelligence(body.payload, user=current_user)


@router.post("/incidents/scoped-insights")
def scoped_insights(
    body: ScopedInsightsRequest,
    current_user: dict[str, Any] = Depends(get_current_user),
) -> list[dict[str, Any]]:
    """Pre-filter incidents to Scoped_Insights before any LLM call (Req 1.13)."""
    return run_scoped_insights(body.incidents, body.scope)


@router.post("/risk/assess")
def assess_risk(
    body: RiskAssessRequest,
    current_user: dict[str, Any] = Depends(get_current_user),
) -> RiskAssessmentResult | dict[str, Any]:
    """Run the Risk Assessment Agent over scoring inputs (Req 2)."""
    return run_risk_assessment(body.scoring_inputs, incident_id=body.incident_id)


@router.post("/rescue/recommend")
def recommend_rescue(
    body: RescueRecommendRequest,
    current_user: dict[str, Any] = Depends(get_current_user),
) -> RescueRecommendationResult | dict[str, Any]:
    """Run the Rescue Coordination Agent over an incident (Req 3)."""
    return run_rescue(body.incident)


@router.post("/resources/allocate")
def allocate_resources(
    body: ResourceAllocateRequest,
    current_user: dict[str, Any] = Depends(get_current_user),
) -> ResourceAllocationResult | dict[str, Any]:
    """Run the Resource Management Agent over a resource request (Req 4)."""
    return run_resource_allocation(body.request)


@router.post("/communication/draft")
def draft_advisory(
    body: CommunicationDraftRequest,
    current_user: dict[str, Any] = Depends(get_current_user),
) -> AdvisoryDraftResult | dict[str, Any]:
    """Draft a public advisory (never publishes; see /communication/publish) (Req 5)."""
    return run_advisory_draft(body.incident)


@router.post("/communication/publish")
def publish_advisory_endpoint(
    body: CommunicationPublishRequest,
    current_user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    """Publish a reviewed advisory through the HIL + RBAC authority gate (Req 5, 14.3, 14.4).

    This is the single HIL-gated endpoint. The router resolves the approver
    identity/role from the authenticated user and only constructs an
    :class:`HILApproval` when the request records a human approval; a request
    without ``approved=True`` passes ``approval=None`` so the authority
    guardrail denies the publish and performs no write.
    """
    approval: HILApproval | None = None
    if body.approved:
        approval = HILApproval(
            approver_user_id=str(current_user.get("id", "")),
            approver_role=str(current_user.get("role", "")),
            action=SideEffectAction.PUBLISH,
            note=body.note,
        )
    return publish_advisory(
        body.draft,
        user_role=str(current_user.get("role", "")),
        approval=approval,
        issued_by_user_id=str(current_user.get("id", "")),
        target=body.target,
    )


@router.post("/evacuation/route")
def evacuation_route(
    body: EvacuationRouteRequestBody,
    current_user: dict[str, Any] = Depends(get_current_user),
) -> EvacuationRouteResult | dict[str, Any]:
    """Run the AI Evacuation Route Agent from an origin point (Req 6)."""
    return run_evacuation_route(
        body.origin,
        area=body.area,
        query=body.query,
        incident_id=body.incident_id,
        persist=body.persist,
        need=body.need,
    )


@router.post("/calls/{room_id}/turn")
def call_turn(
    room_id: str,
    body: CallTurnRequest,
    current_user: dict[str, Any] = Depends(get_current_user),
) -> EmergencyCallTurnResult:
    """Run one AI emergency-call turn for a room (Req 7)."""
    origin = {"lat": body.lat, "lng": body.lng} if body.lat is not None and body.lng is not None else None
    return handle_call_turn(
        room_id, body.utterance, is_ai=body.is_ai, thread_id=body.thread_id, origin=origin
    )


@router.post("/calls/{room_id}/handover")
def call_handover(
    room_id: str,
    body: CallHandoverRequest,
    current_user: dict[str, Any] = Depends(get_current_user),
) -> EmergencyCallTurnResult:
    """Request human handover for an AI call room (Req 7.6, 7.7)."""
    return request_handover(
        room_id,
        requester_id=body.requester_id,
        extracted=body.extracted,
        thread_id=body.thread_id,
    )


@router.post("/calls/{room_id}/end")
def call_end(
    room_id: str,
    body: CallEndRequest,
    current_user: dict[str, Any] = Depends(get_current_user),
) -> EmergencyCallTurnResult:
    """End an AI emergency-call session and write its summary (Req 7.5)."""
    return end_call(
        room_id,
        requester_id=body.requester_id,
        final_status=body.final_status,
        extracted=body.extracted,
        thread_id=body.thread_id,
    )


@router.post("/full-response")
def full_response(
    body: FullResponseRequestBody,
    current_user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any] | Any:
    """Full response for an incident.

    * With a persisted incident id (``incident.id``) this delegates to the
      CANONICAL backend pipeline (same as ``POST /incidents/{id}/assessment``),
      runs it synchronously and returns the persisted assessment. Duplicate
      requests while a run is in progress return the in-progress run.
    * Without an id it keeps the legacy behaviour: an ad-hoc, non-persisted
      supervisor run (risk → rescue [+ resource/advisory]) over the payload.
    """
    incident_id = (body.incident or {}).get("id")
    if incident_id:
        from app.services.intelligence import pipeline

        model, created = pipeline.request_assessment(
            str(incident_id), trigger="manual_reassess"
        )
        if created:
            finished = pipeline.run_assessment(model.id)
            return finished or model
        return model
    return run_full_response(body.incident)
