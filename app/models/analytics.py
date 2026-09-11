from pydantic import BaseModel, ConfigDict, Field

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
    avgMins: int = Field(alias="avg_mins")

    model_config = ConfigDict(populate_by_name=True, from_attributes=True)


class DistrictFrequencyItem(BaseModel):
    district: str
    count: int
    severity: SeverityLevel
    affectedPopulation: int = Field(default=0, validation_alias="affected_population", serialization_alias="affectedPopulation")

    model_config = ConfigDict(populate_by_name=True, extra="allow")


class StateHeatmapItem(BaseModel):
    state: str
    count: int
    severity: SeverityLevel
    affectedPopulation: int = Field(default=0, validation_alias="affected_population", serialization_alias="affectedPopulation")
    responseRate: str = Field(default="-", validation_alias="response_rate", serialization_alias="responseRate")
    avgResolutionHours: str = Field(default="-", validation_alias="avg_resolution_hours", serialization_alias="avgResolutionHours")
    districts: list[DistrictFrequencyItem] = Field(default_factory=list)

    model_config = ConfigDict(populate_by_name=True, extra="allow")


class AnalyticsSummaryResponse(BaseModel):
    totalIncidents: int = Field(validation_alias="total_incidents", serialization_alias="totalIncidents")
    totalResolved: int = Field(validation_alias="total_resolved", serialization_alias="totalResolved")
    resolutionRate: int = Field(validation_alias="resolution_rate", serialization_alias="resolutionRate")
    totalEvacuated: int = Field(validation_alias="total_evacuated", serialization_alias="totalEvacuated")
    avgResponseTimeMin: int = Field(validation_alias="avg_response_time_min", serialization_alias="avgResponseTimeMin")
    incidentTrendPct: float = Field(validation_alias="incident_trend_pct", serialization_alias="incidentTrendPct")
    resolutionRateImprovementPct: float = Field(validation_alias="resolution_rate_improvement_pct", serialization_alias="resolutionRateImprovementPct")
    responseTimeDeltaMin: int = Field(validation_alias="response_time_delta_min", serialization_alias="responseTimeDeltaMin")

    model_config = ConfigDict(populate_by_name=True, from_attributes=True)
