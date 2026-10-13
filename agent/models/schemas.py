"""Pydantic v2 output schemas for the Vanguard Agent AI System.

Every agent output is validated against one of these models before it is
returned (Req 12.1, 12.3). Two conventions are enforced here:

- ``confidence`` is an **integer 0-100**, computed in code (Req 13.3).
- ``media_authenticity`` is a **separate float 0.0-1.0** and is never
  conflated with confidence (Req 1.8).
"""

from __future__ import annotations

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field


class AdvisoryRecommendation(BaseModel):
    """Advisory output returned by the rescue/resource agents (Req 13.3).

    In-memory only: it is returned to the caller and never written to the
    database. Persisted AI output lives in ``incident_assessments`` (rescue)
    and is recomputed on request for resource advice.
    """

    entity_type: Literal["team", "resource"]
    entity_id: str = Field(min_length=1)
    action_text: str
    rationale: str = Field(min_length=1)  # non-empty
    confidence: int = Field(ge=0, le=100)  # INT 0-100
    risk_level: Literal["Low", "Medium", "High", "Critical"]
    model_used: str = Field(min_length=1)  # e.g. "gemini-3.5-flash"


class IncidentIntelligenceResult(BaseModel):
    """Output of the Incident Intelligence Agent (Req 1.15)."""

    disaster_type_id: UUID | None
    state: str | None
    district: str | None
    lat: float | None = Field(default=None, ge=-90, le=90)
    lng: float | None = Field(default=None, ge=-180, le=180)
    severity: Literal["Critical", "High", "Medium", "Low"] | None
    summary: str
    media_authenticity: float | None = Field(default=None, ge=0.0, le=1.0)  # Req 1.8
    status: str  # may be pending-review
    validation_error: str | None = None


class RiskAssessmentResult(BaseModel):
    """Output of the Risk Assessment Agent (Req 2.6)."""

    priority_score: int = Field(ge=0, le=100)
    confidence_score: int = Field(ge=0, le=100)
    projected_affected_population: int = Field(ge=0)
    substitutions: list[str] = Field(default_factory=list)  # Req 2.7
    persistence_failed: bool = False  # Req 2.8
    # Per-factor breakdown from compute_priority: key, label, input, factor 0-1, weight, points.
    factors: list[dict] = Field(default_factory=list)


class RankedTeam(BaseModel):
    """A rescue team with its deterministic ranking metrics (Req 3.4, 3.5)."""

    team_id: UUID
    score: float
    distance_km: float


class ExclusionReason(BaseModel):
    """A team excluded from ranking with the reason it was dropped (Req 3.8)."""

    team_id: UUID
    reason: str


class RescueRecommendationResult(BaseModel):
    """Output of the Rescue Coordination Agent (Req 3)."""

    recommended_team_id: UUID | None
    recommended_personnel: int | None = Field(default=None, ge=1)  # Req 3.6
    ranked_teams: list[RankedTeam] = Field(default_factory=list)
    excluded: list[ExclusionReason] = Field(default_factory=list)  # Req 3.8
    recommendation: AdvisoryRecommendation | None = None
    error: str | None = None  # Req 3.7/3.12


class ResourceAllocationResult(BaseModel):
    """Output of the Resource Management Agent (Req 4.8)."""

    recommended_qty: int = Field(ge=0)
    availability_status: Literal["Critical", "Low Stock", "Sufficient"]
    shortage_qty: int = Field(ge=0)
    recommendation: AdvisoryRecommendation | None = None
    error: str | None = None


class AdvisoryDraftResult(BaseModel):
    """Output of the Public Communication Agent (Req 5.2)."""

    title: str = Field(min_length=1, max_length=120)
    category: Literal["Emergency Alert", "Evacuation Order", "Safety Announcement"]
    severity: Literal["Critical", "High", "Medium", "Low"]
    target_scope: Literal["State", "District", "Radius"]
    body: str = Field(min_length=1, max_length=2000)
    status: str  # requires-human-review (Req 5.3)
    missing_fields: list[str] = Field(default_factory=list)  # Req 5.6


class EvacuationRouteResult(BaseModel):
    """Output of the AI Evacuation Route Agent (Req 6.6)."""

    destination_poi_id: UUID | None
    destination_name: str | None
    distance_km: float | None = Field(default=None, ge=0)
    eta_minutes: int | None = Field(default=None, ge=0)
    safety_level: Literal["Safe", "Caution", "Avoid"] | None
    points: list[list[float]] = Field(default_factory=list)
    error: str | None = None  # Req 6.2/6.8


class EmergencyCallTurnResult(BaseModel):
    """Output of a single turn of the AI Emergency Call Agent (Req 7)."""

    steps: list[str] = Field(default_factory=list, max_length=3)  # <= 3 steps (Req 7.2)
    extracted: dict  # {location, hazard_type} null-equivalent (Req 7.3)
    handover_requested: bool = False
    handover_delivered: bool | None = None
