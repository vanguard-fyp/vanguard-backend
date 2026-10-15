"""Typed data contract for incident intelligence assessments.

This is the single schema shared by the analysis pipeline (writer), the
``/incidents/{id}/assessment*`` and ``/intelligence/*`` endpoints (readers) and
the web console. Every value carries where it came from:

* ``source="observed"``   — external measurement (e.g. Open-Meteo forecast)
* ``source="reported"``   — an officer-entered incident fact
* ``source="calculated"`` — deterministic code with a documented formula
* ``source="llm"``        — language-model interpretation (never numbers)

Unknown / unavailable data is represented explicitly (``status`` fields and
``None`` values) — never by plausible-looking defaults.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

AssessmentStatus = Literal[
    "queued",
    "processing",
    "completed",
    "partial",
    "insufficient_evidence",
    "failed",
    "superseded",
]
StageStatus = Literal["ok", "unavailable", "insufficient_evidence", "failed", "skipped", "flagged"]
ValueSource = Literal["observed", "reported", "calculated", "llm", "external"]

PIPELINE_VERSION = "incident-intel-v2"
EXPOSURE_MODEL_VERSION = "exposure-v1"
STAFFING_RULE_VERSION = "staffing-v1"
REASONING_PROMPT_VERSION = "impact-reasoning-v3"


class EvidenceItem(BaseModel):
    """Provenance of one dataset used by the assessment."""

    key: str
    label: str
    source: str
    status: Literal["available", "unavailable", "partial"]
    retrieved_at: str | None = None
    coverage: str | None = None
    detail: str | None = None


class PriorityFactor(BaseModel):
    """One input of the weighted priority model (agent/nodes/risk/compute_priority.py)."""

    key: str
    label: str
    input: Any = None
    factor: float = Field(ge=0, le=1, description="0-1 rating of this aspect")
    weight: float = Field(ge=0, le=1)
    points: float = Field(ge=0, le=100, description="weight x factor x 100; points sum to the score")
    source: ValueSource | Literal["default"] | None = None


class ScoringBlock(BaseModel):
    priority_score: int | None = Field(default=None, ge=0, le=100)
    priority_scale: str = "0-100 (higher = more urgent); weighted linear model, agent/nodes/risk/compute_priority.py"
    confidence_score: int | None = Field(default=None, ge=0, le=100)
    confidence_meaning: str = (
        "Input-completeness confidence 0-100: starts at 100 and is reduced for every "
        "scoring input that had to be defaulted and for low-clarity inputs. It is NOT "
        "a probability that the incident is severe."
    )
    inputs_used: dict[str, Any] = Field(default_factory=dict)
    input_sources: dict[str, ValueSource] = Field(default_factory=dict)
    substitutions: list[str] = Field(default_factory=list)
    factors: list[PriorityFactor] = Field(default_factory=list)
    # The wider event this incident belongs to (intelligence/events.py), if any:
    # combined priority and suggested level of the related incidents together.
    wider_event: dict[str, Any] | None = None


class PopulationBlock(BaseModel):
    status: StageStatus
    reported_affected_population: int | None = None
    reported_casualties: int | None = None
    estimated_exposed_population: int | None = None
    method: str | None = None
    district_population: int | None = None
    district_population_year: int | None = None
    district_area_km2: float | None = None
    impact_radius_km: float | None = None
    administrative_area_id: str | None = None
    district: str | None = None
    state: str | None = None
    resolution: str | None = None
    note: str | None = None


class ForecastPoint(BaseModel):
    hour_offset: int = Field(ge=0)
    valid_time: str | None = None
    cumulative_precip_mm: float | None = None
    estimated_exposed_population: int | None = Field(default=None, ge=0)
    growth_factor: float | None = None
    # Hazard-specific reading behind the step, e.g. "AQI 168 (Unhealthy)" or
    # "42 mm rain; river 310 m³/s (1.6× today) by then".
    driver_note: str | None = None
    driver_value: float | None = None


class ForecastBlock(BaseModel):
    status: StageStatus
    model: str = EXPOSURE_MODEL_VERSION
    metric: str = "estimated_exposed_population"
    metric_unit: str = "people (modelled, not observed)"
    time_axis: str = "hours after assessment generation (Asia/Kuala_Lumpur)"
    driver: str | None = None
    # Starting point of the projection. "reported" = the latest officer-reported
    # affected population (so the projected path continues the confirmed series);
    # "modelled" = exposure estimate, used only when nothing was reported.
    baseline_population: int | None = None
    baseline_source: Literal["reported", "modelled"] | None = None
    horizon_hours: int | None = None
    requested_horizons: list[int] = Field(default_factory=list)
    unavailable_horizons: list[int] = Field(default_factory=list)
    points: list[ForecastPoint] = Field(default_factory=list)
    reference_rainfall_mm: float | None = None
    hazard_family: str | None = None
    note: str | None = None


class AccessConstraint(BaseModel):
    code: str
    severity: Literal["info", "moderate", "severe"]
    description: str
    source: ValueSource
    evidence: str


class AccessBlock(BaseModel):
    status: StageStatus
    reported_accessibility_score: int | None = None
    reported_infrastructure_damage: str | None = None
    teams_route_checked: int = 0
    teams_routable: int = 0
    nearest_road_distance_km: float | None = None
    nearest_road_duration_min: float | None = None
    constraints: list[AccessConstraint] = Field(default_factory=list)


class ImpactAnalysisBlock(BaseModel):
    status: StageStatus
    source: Literal["llm"] = "llm"
    summary: str | None = None
    key_impacts: list[str] = Field(default_factory=list)
    access_considerations: list[str] = Field(default_factory=list)
    uncertainties: list[str] = Field(default_factory=list)
    missing_evidence: list[str] = Field(default_factory=list)
    model: str | None = None
    prompt_version: str = REASONING_PROMPT_VERSION
    reason: str | None = None


class DecisionRecommendationBlock(BaseModel):
    status: StageStatus
    source: Literal["llm"] = "llm"
    recommended_action: str | None = None
    rationale: str | None = None
    urgency: Literal["Immediate", "Within 6h", "Within 24h", "Monitor"] | None = None
    advisory_only: bool = True
    note: str = "AI recommendation only. Requires review and approval by an authorised officer."


class SuggestedTeam(BaseModel):
    team_id: str
    display_id: str | None = None
    name: str | None = None
    agency: str | None = None
    specialization: str | None = None
    recommended_personnel: int = Field(ge=1)
    available_personnel: int = Field(ge=0)
    road_distance_km: float | None = None
    rank_score: float | None = None
    rationale: str


class RescueBlock(BaseModel):
    status: StageStatus
    required_personnel: int | None = None
    required_personnel_basis: str | None = None
    suggested_teams: list[SuggestedTeam] = Field(default_factory=list)
    covered_personnel: int = 0
    shortfall_personnel: int = 0
    excluded: list[dict[str, Any]] = Field(default_factory=list)
    mission_title: str | None = None
    mission_objective: str | None = None
    advisory_only: bool = True
    reason: str | None = None


class IncidentAssessment(BaseModel):
    """API representation of one ``incident_assessments`` row."""

    model_config = ConfigDict(extra="ignore")

    id: str
    incident_id: str
    version: int
    status: AssessmentStatus
    trigger: str
    created_at: str | None = None
    started_at: str | None = None
    completed_at: str | None = None
    error: str | None = None
    priority_score: float | None = None
    confidence_score: int | None = None
    estimated_affected_population: int | None = None
    forecast_horizon_hours: int | None = None
    scoring: dict[str, Any] = Field(default_factory=dict)
    population: dict[str, Any] = Field(default_factory=dict)
    forecast: dict[str, Any] = Field(default_factory=dict)
    access_constraints: dict[str, Any] = Field(default_factory=dict)
    impact_analysis: dict[str, Any] = Field(default_factory=dict)
    decision_recommendation: dict[str, Any] = Field(default_factory=dict)
    rescue_recommendation: dict[str, Any] = Field(default_factory=dict)
    evidence: list[dict[str, Any]] = Field(default_factory=list)
    # Advisory "is this report likely real?" check (see intelligence/credibility.py).
    credibility: dict[str, Any] = Field(default_factory=dict)
    assumptions: list[Any] = Field(default_factory=list)
    uncertainty: list[Any] = Field(default_factory=list)
    validation_flags: list[Any] = Field(default_factory=list)
    stage_status: dict[str, Any] = Field(default_factory=dict)
    model_metadata: dict[str, Any] = Field(default_factory=dict)
    is_stale: bool = False


class IntelligenceOverviewItem(BaseModel):
    """One row of the Disaster Intelligence overview (ranked)."""

    incident: dict[str, Any]
    assessment: IncidentAssessment | None = None
    priority_rank: int | None = None
    analysis_state: Literal[
        "not_analysed", "queued", "processing", "completed", "partial",
        "insufficient_evidence", "failed",
    ]


class IntelligenceOverview(BaseModel):
    items: list[IntelligenceOverviewItem]
    total: int
    limit: int
    offset: int
    ranking_method: str = (
        "Ranked by latest assessment priority_score (desc), then confidence_score (desc), "
        "then incident occurred_at (asc), then display_id (asc). Incidents without a "
        "completed assessment are listed after ranked incidents and have no rank."
    )
    generated_at: str


__all__ = [
    "AccessBlock",
    "AccessConstraint",
    "AssessmentStatus",
    "DecisionRecommendationBlock",
    "EvidenceItem",
    "ForecastBlock",
    "ForecastPoint",
    "ImpactAnalysisBlock",
    "IncidentAssessment",
    "IntelligenceOverview",
    "IntelligenceOverviewItem",
    "PopulationBlock",
    "PriorityFactor",
    "RescueBlock",
    "ScoringBlock",
    "SuggestedTeam",
    "PIPELINE_VERSION",
    "EXPOSURE_MODEL_VERSION",
    "STAFFING_RULE_VERSION",
    "REASONING_PROMPT_VERSION",
]
