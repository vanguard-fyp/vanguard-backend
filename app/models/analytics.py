from pydantic import BaseModel, ConfigDict

from app.models.common import SeverityLevel


class MonthlyTrendItem(BaseModel):
    month: str
    incidents: int
    resolved: int


class DisasterTypeDistributionItem(BaseModel):
    name: str
    value: int
    color: str


class AgencyResponseTimeItem(BaseModel):
    agency: str
    avg_mins: int

    model_config = ConfigDict(populate_by_name=True, from_attributes=True)


class DistrictFrequencyItem(BaseModel):
    district: str
    count: int
    severity: SeverityLevel
    affected_population: int = 0

    model_config = ConfigDict(populate_by_name=True, extra="allow")


class StateHeatmapItem(BaseModel):
    state: str
    count: int
    severity: SeverityLevel
    affected_population: int = 0
    response_rate: str = "-"
    avg_resolution_hours: str = "-"
    districts: list[DistrictFrequencyItem] = []

    model_config = ConfigDict(populate_by_name=True, extra="allow")


class AnalyticsSummaryResponse(BaseModel):
    total_incidents: int
    total_resolved: int
    resolution_rate: int
    total_evacuated: int
    avg_response_time_min: int
    incident_trend_pct: float
    resolution_rate_improvement_pct: float
    response_time_delta_min: int

    model_config = ConfigDict(populate_by_name=True, from_attributes=True)
