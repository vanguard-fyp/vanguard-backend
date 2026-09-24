from typing import Any, List, Literal, Optional, Tuple, Union
from pydantic import AliasChoices, BaseModel, ConfigDict, Field, model_validator

from app.models.common import DisasterLevel, DisasterType, IncidentStatus, SeverityLevel


# -------------------------------------------------------------
# Metrology & Trigger Alert Schemas
# -------------------------------------------------------------
class MetrologyReading(BaseModel):
    metric: str
    value: Union[float, str]
    unit: str
    threshold: Union[float, str]
    station: Optional[str] = None
    status: Optional[str] = None
    timestamp: Optional[str] = None
    recordedAt: Optional[str] = None

    model_config = ConfigDict(populate_by_name=True, extra="allow")


class TriggerAlert(BaseModel):
    id: str
    source: str
    readings: List[MetrologyReading] = Field(default_factory=list)
    predictedProbability: Optional[float] = None
    predictedOnset: Optional[str] = None
    triggeredAt: Optional[str] = None
    confidenceScore: Optional[float] = None
    suggestedDisasterLevel: Optional[str] = None
    predictionWindow: Optional[str] = None
    status: Optional[str] = None
    district: Optional[str] = None
    severity: Optional[SeverityLevel] = None

    model_config = ConfigDict(populate_by_name=True, extra="allow")


class ImpactSnapshot(BaseModel):
    timestamp: str
    affectedPopulation: int = Field(validation_alias=AliasChoices("affected_population", "affectedPopulation"))
    severity: SeverityLevel
    impactRadiusKm: float = Field(validation_alias=AliasChoices("impact_radius_km", "impactRadiusKm"))
    note: Optional[str] = None
    isPredicted: bool = Field(default=False, validation_alias=AliasChoices("is_predicted", "isPredicted"))
    stage: Optional[str] = None

    model_config = ConfigDict(populate_by_name=True, extra="allow")


# -------------------------------------------------------------
# Incident Schemas
# -------------------------------------------------------------
class IncidentBase(BaseModel):
    title: str
    type: DisasterType
    location: str
    state: str
    district: str
    postcode: str = Field(validation_alias=AliasChoices("postcode", "postCode"))
    coordinates: Tuple[float, float]
    severity: SeverityLevel
    disasterLevel: DisasterLevel = Field(validation_alias=AliasChoices("disaster_level", "disasterLevel"))
    # Occurrence / start time of the disaster (renamed from `timestamp` for clarity)
    occurredAt: str = Field(validation_alias=AliasChoices("occurred_at", "occurredAt", "timestamp"))
    source: str
    affectedPopulation: int = Field(
        ge=0, default=0, validation_alias=AliasChoices("affected_population", "affectedPopulation")
    )
    casualtiesCount: int = Field(
        ge=0, default=0, validation_alias=AliasChoices("casualties_count", "casualtiesCount")
    )
    infrastructureDamage: Literal["Severe", "Moderate", "Minor", "None"] = Field(
        default="None", validation_alias=AliasChoices("infrastructure_damage", "infrastructureDamage")
    )
    accessibilityScore: int = Field(
        ge=0, le=100, default=50, validation_alias=AliasChoices("accessibility_score", "accessibilityScore")
    )
    weatherCondition: Optional[str] = Field(
        default="Normal / Clear", validation_alias=AliasChoices("weather_condition", "weatherCondition")
    )
    description: str
    sourceType: Optional[Literal["Metrological / Sensor", "Citizen Reported", "Agency Patrol", "Emergency 999"]] = Field(
        default="Agency Patrol", validation_alias=AliasChoices("source_type", "sourceType")
    )
    reportedByUserId: Optional[str] = Field(
        default=None, validation_alias=AliasChoices("reported_by_user_id", "reportedByUserId", "user_id", "userId")
    )
    reporterName: Optional[str] = Field(
        default=None, validation_alias=AliasChoices("reporter_name", "reporterName")
    )
    reporterContact: Optional[str] = Field(
        default=None, validation_alias=AliasChoices("reporter_contact", "reporterContact")
    )
    verifiedBy: Optional[str] = Field(
        default=None, validation_alias=AliasChoices("verified_by", "verifiedBy")
    )
    verifiedByUserId: Optional[str] = Field(
        default=None, validation_alias=AliasChoices("verified_by_user_id", "verifiedByUserId")
    )
    verifiedAt: Optional[str] = Field(
        default=None, validation_alias=AliasChoices("verified_at", "verifiedAt")
    )
    resolvedAt: Optional[str] = Field(
        default=None, validation_alias=AliasChoices("resolved_at", "resolvedAt", "end_date", "endDate")
    )
    resolvedByUserId: Optional[str] = Field(
        default=None, validation_alias=AliasChoices("resolved_by_user_id", "resolvedByUserId")
    )
    endDate: Optional[str] = Field(
        default=None, validation_alias=AliasChoices("end_date", "endDate", "resolved_at", "resolvedAt")
    )
    rejectionReason: Optional[str] = Field(
        default=None, validation_alias=AliasChoices("rejection_reason", "rejectionReason")
    )
    aiPriorityScore: float = Field(
        ge=0, le=100, default=50.0, validation_alias=AliasChoices("ai_priority_score", "aiPriorityScore")
    )
    displayId: Optional[str] = Field(
        default=None, validation_alias=AliasChoices("display_id", "displayId")
    )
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
    status: Optional[IncidentStatus] = Field(default="Unverified")


class IncidentUpdate(BaseModel):
    title: Optional[str] = None
    type: Optional[DisasterType] = None
    location: Optional[str] = None
    state: Optional[str] = None
    district: Optional[str] = None
    postcode: Optional[str] = Field(default=None, validation_alias=AliasChoices("postcode", "postCode"))
    coordinates: Optional[Tuple[float, float]] = None
    severity: Optional[SeverityLevel] = None
    disasterLevel: Optional[DisasterLevel] = Field(default=None, validation_alias=AliasChoices("disaster_level", "disasterLevel"))
    status: Optional[IncidentStatus] = None
    sourceType: Optional[Literal["Metrological / Sensor", "Citizen Reported", "Agency Patrol", "Emergency 999"]] = Field(
        default=None, validation_alias=AliasChoices("source_type", "sourceType")
    )
    reportedByUserId: Optional[str] = Field(
        default=None, validation_alias=AliasChoices("reported_by_user_id", "reportedByUserId", "user_id", "userId")
    )
    reporterName: Optional[str] = Field(
        default=None, validation_alias=AliasChoices("reporter_name", "reporterName")
    )
    affectedPopulation: Optional[int] = Field(
        default=None, validation_alias=AliasChoices("affected_population", "affectedPopulation")
    )
    casualtiesCount: Optional[int] = Field(
        default=None, validation_alias=AliasChoices("casualties_count", "casualtiesCount")
    )
    infrastructureDamage: Optional[Literal["Severe", "Moderate", "Minor", "None"]] = Field(
        default=None, validation_alias=AliasChoices("infrastructure_damage", "infrastructureDamage")
    )
    accessibilityScore: Optional[int] = Field(
        default=None, validation_alias=AliasChoices("accessibility_score", "accessibilityScore")
    )
    weatherCondition: Optional[str] = Field(
        default=None, validation_alias=AliasChoices("weather_condition", "weatherCondition")
    )
    description: Optional[str] = None
    reporterContact: Optional[str] = Field(
        default=None, validation_alias=AliasChoices("reporter_contact", "reporterContact")
    )
    verifiedBy: Optional[str] = Field(
        default=None, validation_alias=AliasChoices("verified_by", "verifiedBy")
    )
    verifiedByUserId: Optional[str] = Field(
        default=None, validation_alias=AliasChoices("verified_by_user_id", "verifiedByUserId")
    )
    verifiedAt: Optional[str] = Field(
        default=None, validation_alias=AliasChoices("verified_at", "verifiedAt")
    )
    resolvedAt: Optional[str] = Field(
        default=None, validation_alias=AliasChoices("resolved_at", "resolvedAt", "end_date", "endDate")
    )
    resolvedByUserId: Optional[str] = Field(
        default=None, validation_alias=AliasChoices("resolved_by_user_id", "resolvedByUserId")
    )
    endDate: Optional[str] = Field(
        default=None, validation_alias=AliasChoices("end_date", "endDate", "resolved_at", "resolvedAt")
    )
    rejectionReason: Optional[str] = Field(
        default=None, validation_alias=AliasChoices("rejection_reason", "rejectionReason")
    )
    aiPriorityScore: Optional[float] = Field(
        default=None, validation_alias=AliasChoices("ai_priority_score", "aiPriorityScore")
    )
    displayId: Optional[str] = Field(
        default=None, validation_alias=AliasChoices("display_id", "displayId")
    )

    model_config = ConfigDict(populate_by_name=True)


class IncidentLog(BaseModel):
    """Single operational audit log entry for an incident, linked to users table."""
    id: Union[str, int]
    incidentId: str = Field(validation_alias=AliasChoices("incident_id", "incidentId"))
    actorUserId: Optional[str] = Field(
        default=None, validation_alias=AliasChoices("actor_user_id", "actorUserId", "user_id")
    )
    actor: str
    actorRole: Optional[str] = Field(
        default=None, validation_alias=AliasChoices("actor_role", "actorRole")
    )
    actorAgency: Optional[str] = Field(
        default=None, validation_alias=AliasChoices("actor_agency", "actorAgency")
    )
    action: str
    detail: Optional[str] = None
    loggedAt: str = Field(validation_alias=AliasChoices("logged_at", "loggedAt"))

    model_config = ConfigDict(populate_by_name=True)


class IncidentResponse(IncidentBase):
    id: str
    status: IncidentStatus
    created_at: Optional[str] = None
    actionLog: List[IncidentLog] = Field(default_factory=list)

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
