"""FastAPI-facing façade for the agent layer (Req 12.1, 14.1, 17.1).

``agent.app`` is the stable boundary the FastAPI routers call into. It exposes
one thin entry function per agent plus one per multi-agent workflow. Each entry
function runs the input-validation guardrail first where a request schema
applies (Req 14.1), delegates to the matching agent/workflow entry function, and
returns a validated Pydantic result (Req 12.1).

No FastAPI request/response objects are imported here or in the agent layer, so
the whole package stays standalone-importable and unit-/property-testable
(Req 17.1). The implementations live in :mod:`agent.app.entrypoints`; they are
re-exported here so callers can simply ``from agent.app import run_full_response``.
"""

from agent.app.entrypoints import (
    AdvisoryDraftRequest,
    EvacuationRouteRequest,
    FullResponseRequest,
    IncidentIntelligenceRequest,
    RescueRequest,
    ResourceAllocationRequest,
    RiskAssessmentRequest,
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
    "IncidentIntelligenceRequest",
    "RiskAssessmentRequest",
    "RescueRequest",
    "ResourceAllocationRequest",
    "AdvisoryDraftRequest",
    "EvacuationRouteRequest",
    "FullResponseRequest",
]
