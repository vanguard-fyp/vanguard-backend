from typing import Any, List, Literal, Optional, Tuple
from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.models.common import DisasterLevel, DisasterType, IncidentStatus, SeverityLevel


# -------------------------------------------------------------
# Metrology & Trigger Alert Schemas
# -------------------------------------------------------------
class MetrologyReading(BaseModel):
    metric: Literal["Rainfall", "RiverLevel", "WindSpeed", "SeismicActivity", "SoilMoisture"]
    value: float
    unit: str
    threshold: float
    station: str
    recordedAt: str


class TriggerAlert(BaseModel):
    id: str
    source: str
    readings: List[MetrologyReading]
    predictedProbability: float
    predictedOnset: str
    triggeredAt: str


class ImpactSnapshot(BaseModel):
    timestamp: str
    affectedPopulation: int = Field(validation_alias="affected_population")
    severity: SeverityLevel
    impactRadiusKm: float = Field(validation_alias="impact_radius_km")
    note: Optional[str] = None

    model_config = ConfigDict(populate_by_name=True)


# -------------------------------------------------------------
# Incident Schemas
# -------------------------------------------------------------
class IncidentBase(BaseModel):
    title: str
    type: DisasterType
    location: str
    state: str
    district: str
    coordinates: Tuple[float, float]
    severity: SeverityLevel
    disasterLevel: DisasterLevel = Field(validation_alias="disaster_level")
    source: str
    affectedPopulation: int = Field(ge=0, default=0, validation_alias="affected_population")
    casualtiesCount: int = Field(ge=0, default=0, validation_alias="casualties_count")
    infrastructureDamage: Literal["Severe", "Moderate", "Minor", "None"] = Field(
        default="None", validation_alias="infrastructure_damage"
    )
    accessibilityScore: int = Field(ge=0, le=100, default=50, validation_alias="accessibility_score")
    weatherCondition: str = Field(validation_alias="weather_condition")
    description: str
    reporterContact: Optional[str] = Field(default=None, validation_alias="reporter_contact")
    verifiedBy: Optional[str] = Field(default=None, validation_alias="verified_by")
    aiPriorityScore: float = Field(ge=0, le=100, default=50.0, validation_alias="ai_priority_score")
    triggerAlert: Optional[TriggerAlert] = None
    impactTimeline: Optional[List[ImpactSnapshot]] = None

    model_config = ConfigDict(populate_by_name=True)

    @model_validator(mode="before")
    @classmethod
    def _merge_lat_lng(cls, data: Any) -> Any:
        """Convert Supabase lat/lng columns into the coordinates tuple the API returns."""
        if isinstance(data, dict) and "lat" in data and "lng" in data and "coordinates" not in data:
            data = dict(data)
            data["coordinates"] = (data.pop("lat"), data.pop("lng"))
        return data


class IncidentCreate(IncidentBase):
    pass


class IncidentUpdate(BaseModel):
    title: Optional[str] = None
    severity: Optional[SeverityLevel] = None
    status: Optional[IncidentStatus] = None
    affectedPopulation: Optional[int] = Field(default=None, validation_alias="affected_population")
    casualtiesCount: Optional[int] = Field(default=None, validation_alias="casualties_count")
    infrastructureDamage: Optional[Literal["Severe", "Moderate", "Minor", "None"]] = Field(
        default=None, validation_alias="infrastructure_damage"
    )
    accessibilityScore: Optional[int] = Field(default=None, validation_alias="accessibility_score")
    weatherCondition: Optional[str] = Field(default=None, validation_alias="weather_condition")
    description: Optional[str] = None
    verifiedBy: Optional[str] = Field(default=None, validation_alias="verified_by")
    aiPriorityScore: Optional[float] = Field(default=None, validation_alias="ai_priority_score")

    model_config = ConfigDict(populate_by_name=True)


class IncidentResponse(IncidentBase):
    id: str
    timestamp: str
    status: IncidentStatus
    created_at: Optional[str] = None

    model_config = ConfigDict(populate_by_name=True, from_attributes=True)


# -------------------------------------------------------------
# Map POI Schemas
# -------------------------------------------------------------
class POICapacity(BaseModel):
    current: int
    max: int


class MapPOIBase(BaseModel):
    name: str
    category: Literal["Shelter", "Hospital", "School", "Utility", "Rescue Team", "Road Closure"]
    coordinates: Tuple[float, float]
    status: Literal["Operational", "Near Capacity", "Full", "Damaged", "Active"]
    capacity: Optional[POICapacity] = None
    details: str
    contact: Optional[str] = None

    @model_validator(mode="before")
    @classmethod
    def _merge_lat_lng(cls, data: Any) -> Any:
        """Convert Supabase lat/lng columns into the coordinates tuple."""
        if isinstance(data, dict) and "lat" in data and "lng" in data and "coordinates" not in data:
            data = dict(data)
            cap_cur = data.pop("capacity_current", None)
            cap_max = data.pop("capacity_max", None)
            if cap_cur is not None and cap_max is not None and "capacity" not in data:
                data["capacity"] = {"current": cap_cur, "max": cap_max}
            data["coordinates"] = (data.pop("lat"), data.pop("lng"))
        return data


class MapPOICreate(MapPOIBase):
    pass


class MapPOIUpdate(BaseModel):
    name: Optional[str] = None
    category: Optional[Literal["Shelter", "Hospital", "School", "Utility", "Rescue Team", "Road Closure"]] = None
    coordinates: Optional[Tuple[float, float]] = None
    status: Optional[Literal["Operational", "Near Capacity", "Full", "Damaged", "Active"]] = None
    capacity: Optional[POICapacity] = None
    details: Optional[str] = None
    contact: Optional[str] = None


class MapPOIResponse(MapPOIBase):
    id: str
