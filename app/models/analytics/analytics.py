from typing import Optional

from pydantic import BaseModel, ConfigDict

from app.models.common import SeverityLevel


class MonthlyTrendItem(BaseModel):
    month: str
    incidents: int
    resolved: int


class DisasterTypeDistributionItem(BaseModel):
    name: str
    value: int  # incident count
    percent: float = 0.0  # share of all incidents in the selection
    color: str


class AgencyResponseTimeItem(BaseModel):
    agency: str
    # Mean minutes from incident occurrence to the team's first assignment; null = no measurements.
    avg_mins: Optional[int] = None
    samples: int = 0
    excluded: int = 0

    model_config = ConfigDict(populate_by_name=True, from_attributes=True)


class DistrictFrequencyItem(BaseModel):
    district: str
    count: int
    severity: Optional[SeverityLevel] = None
    affected_population: int = 0


class StateHeatmapItem(BaseModel):
    state: str
    count: int
    severity: Optional[SeverityLevel] = None
    affected_population: int = 0
    resolved_pct: Optional[float] = None
    avg_resolution_hours: Optional[float] = None
    districts: list[DistrictFrequencyItem] = []

    model_config = ConfigDict(populate_by_name=True, extra="allow")


class AnalyticsSummaryResponse(BaseModel):
    year: str
    comparison_year: str
    # Display names for the periods, e.g. "2026" or "NEM 2025/26".
    period_label: Optional[str] = None
    comparison_label: Optional[str] = None
    total_incidents: int
    total_resolved: int
    resolution_rate: Optional[int] = None
    total_affected_reported: int
    avg_response_time_min: Optional[int] = None
    response_samples: int = 0
    incident_trend_pct: Optional[float] = None
    resolution_rate_improvement_pct: Optional[float] = None
    response_time_delta_min: Optional[int] = None

    model_config = ConfigDict(populate_by_name=True, from_attributes=True)
