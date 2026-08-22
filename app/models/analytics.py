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
    avgMins: int = Field(validation_alias="avg_mins")

    model_config = ConfigDict(populate_by_name=True)


class StateHeatmapItem(BaseModel):
    state: str
    count: int
    severity: SeverityLevel
