from datetime import datetime
from typing import Any, Dict, List, Literal, Optional, Tuple, Union
from uuid import UUID
from pydantic import AliasChoices, BaseModel, ConfigDict, Field, field_validator, model_validator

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
    recorded_at: Optional[str] = None

    model_config = ConfigDict(populate_by_name=True, extra="allow")


class TriggerAlert(BaseModel):
    id: str
    source: str
    readings: List[MetrologyReading] = Field(default_factory=list)
    predicted_probability: Optional[float] = None
    predicted_onset: Optional[str] = None
    triggered_at: Optional[str] = None
    confidence_score: Optional[float] = None
    suggested_disaster_level: Optional[str] = None
    prediction_window: Optional[str] = None
    status: Optional[str] = None
    district: Optional[str] = None
    severity: Optional[SeverityLevel] = None

    model_config = ConfigDict(populate_by_name=True, extra="allow")


class ImpactSnapshot(BaseModel):
    timestamp: str
    affected_population: int
    casualties_count: int = 0
    severity: Optional[SeverityLevel] = None
    impact_radius_km: Optional[float] = None
    note: Optional[str] = None
    is_predicted: bool = False
    stage: Optional[str] = None

    model_config = ConfigDict(populate_by_name=True, extra="allow")


# -------------------------------------------------------------
# Incident Schemas
# -------------------------------------------------------------
FactState = Literal["reported", "verified", "disputed", "unknown"]
FACT_FIELDS = (
    "severity",
    "affected_population",
    "casualties_count",
    "infrastructure_damage",
    "accessibility_score",
    "weather_condition",
)
MAX_MEDIA_REFERENCES = 10


def _validate_media_refs(urls: Optional[List[str]]) -> Optional[List[str]]:
    """Reject inline base64 payloads; accept storage refs or http(s) URLs only."""
    if urls is None:
        return None
    clean: List[str] = []
    for u in urls:
        text = str(u or "").strip()
        if not text:
            continue
        if text.startswith("data:"):
            raise ValueError("Inline (base64) media is not accepted; upload the file first.")
        if len(text) > 1024:
            raise ValueError("Media reference is too long.")
        if not (text.startswith("storage://") or text.startswith("https://") or text.startswith("http://")):
            raise ValueError("Media reference must be a storage:// path or an http(s) URL.")
        if text not in clean:
            clean.append(text)
    if len(clean) > MAX_MEDIA_REFERENCES:
        raise ValueError(f"At most {MAX_MEDIA_REFERENCES} media attachments are allowed.")
    return clean


class IncidentBase(BaseModel):
    title: str
    type: DisasterType
    location: str
    state: str = "Selangor"
    district: str = "Unknown"
    postcode: Optional[str] = None
    administrative_area_id: Optional[str] = None
    administrative_district: Optional[str] = None
    coordinates: Tuple[float, float]
    severity: SeverityLevel = "Medium"
    disaster_level: DisasterLevel = "Level 1: District"
    occurred_at: str = ""
    source: str = "Citizen Report"
    affected_population: int = Field(ge=0, default=0)
    casualties_count: int = Field(ge=0, default=0)
    infrastructure_damage: Literal["Severe", "Moderate", "Minor", "None"] = "None"
    accessibility_score: int = Field(ge=0, le=100, default=50)
    weather_condition: Optional[str] = None
    description: str
    reported_by_user_id: Optional[str] = None
    reporter_name: Optional[str] = None
    reporter_contact: Optional[str] = None
    verified_by_user_id: Optional[str] = None
    verified_at: Optional[str] = None
    resolved_at: Optional[str] = None
    resolved_by_user_id: Optional[str] = None
    rejection_reason: Optional[str] = None
    ai_priority_score: Optional[float] = Field(ge=0, le=100, default=None)
    field_verification: Dict[str, FactState] = Field(default_factory=dict)
    display_id: Optional[str] = None
    media_urls: List[str] = Field(default_factory=list)
    trigger_alert: Optional[TriggerAlert] = None
    impact_timeline: Optional[List[ImpactSnapshot]] = None
    # Enrichment-only fields (not stored in DB)
    verified_by: Optional[str] = None
    verified_by_role: Optional[str] = None
    verified_by_agency: Optional[str] = None
    outcome_notes: Optional[str] = None

    model_config = ConfigDict(populate_by_name=True)

    @model_validator(mode="before")
    @classmethod
    def _merge_lat_lng(cls, data: Any) -> Any:
        """Convert Supabase lat/lng columns into the coordinates tuple the API returns."""
        if isinstance(data, dict) and "lat" in data and "lng" in data and "coordinates" not in data:
            data = dict(data)
            data["coordinates"] = (data.pop("lat"), data.pop("lng"))
        if isinstance(data, dict) and data.get("field_verification") is None:
            data = dict(data)
            # pyrefly: ignore[implicit-any-empty-container]
            data["field_verification"] = {}
        return data


class IncidentCreate(IncidentBase):
    status: Optional[IncidentStatus] = Field(default="Unverified")

    @field_validator("media_urls")
    @classmethod
    def _check_media(cls, v: List[str]) -> List[str]:
        return _validate_media_refs(v) or []

    @field_validator("field_verification")
    @classmethod
    def _check_fields(cls, v: Dict[str, str]) -> Dict[str, str]:
        unknown = [k for k in v if k not in FACT_FIELDS]
        if unknown:
            raise ValueError(f"Unknown fact field(s) in field_verification: {', '.join(unknown)}")
        return v

    @field_validator("coordinates")
    @classmethod
    def _check_coords(cls, v: Tuple[float, float]) -> Tuple[float, float]:
        lat, lng = v
        if not (-90 <= lat <= 90 and -180 <= lng <= 180):
            raise ValueError("Coordinates out of range.")
        if lat == 0 and lng == 0:
            raise ValueError("Coordinates (0, 0) are not a valid incident location.")
        return v


class IncidentUpdate(BaseModel):
    title: Optional[str] = None
    type: Optional[DisasterType] = None
    location: Optional[str] = None
    state: Optional[str] = None
    district: Optional[str] = None
    postcode: Optional[str] = None
    administrative_area_id: Optional[str] = None
    coordinates: Optional[Tuple[float, float]] = None
    severity: Optional[SeverityLevel] = None
    disaster_level: Optional[DisasterLevel] = None
    status: Optional[IncidentStatus] = None
    reported_by_user_id: Optional[str] = None
    reporter_name: Optional[str] = None
    affected_population: Optional[int] = None
    casualties_count: Optional[int] = None
    infrastructure_damage: Optional[Literal["Severe", "Moderate", "Minor", "None"]] = None
    accessibility_score: Optional[int] = None
    weather_condition: Optional[str] = None
    description: Optional[str] = None
    reporter_contact: Optional[str] = None
    verified_by_user_id: Optional[str] = None
    verified_at: Optional[str] = None
    resolved_at: Optional[str] = None
    resolved_by_user_id: Optional[str] = None
    rejection_reason: Optional[str] = None
    display_id: Optional[str] = None
    media_urls: Optional[List[str]] = None
    outcome_notes: Optional[str] = None
    field_verification: Optional[Dict[str, FactState]] = None

    model_config = ConfigDict(populate_by_name=True)

    @field_validator("media_urls")
    @classmethod
    def _check_media(cls, v: Optional[List[str]]) -> Optional[List[str]]:
        return _validate_media_refs(v)


class IncidentLog(BaseModel):
    """Single operational audit log entry for an incident, linked to users table."""
    id: Union[str, int]
    incident_id: str
    actor_user_id: Optional[str] = None
    actor: str
    actor_role: Optional[str] = None
    actor_agency: Optional[str] = None
    action: str
    detail: Optional[str] = None
    logged_at: str

    model_config = ConfigDict(populate_by_name=True)


class IncidentAnalysisRef(BaseModel):
    """Pointer to the analysis run triggered by a create/update (if any)."""

    assessment_id: str
    status: str
    version: int


class IncidentResponse(IncidentBase):
    id: str
    display_id: str
    status: IncidentStatus
    created_at: Optional[str] = None
    action_log: List[IncidentLog] = Field(default_factory=list)
    analysis: Optional[IncidentAnalysisRef] = None

    model_config = ConfigDict(populate_by_name=True, from_attributes=True)


class RoutePoint(BaseModel):
    lat: float
    lng: float

    model_config = ConfigDict(populate_by_name=True)


class EvacuationRouteResponse(BaseModel):
    id: str
    name: str
    destination_name: Optional[str] = None
    distance_km: Optional[float] = None
    eta_minutes: Optional[int] = None
    safety_level: Optional[Literal["Safe", "Caution", "Avoid"]] = "Safe"
    recommendation: Optional[str] = None
    generated_at: Optional[str] = None
    points: List[RoutePoint] = Field(default_factory=list)

    model_config = ConfigDict(populate_by_name=True, from_attributes=True)


# -------------------------------------------------------------
# Assistance Request Schemas (citizen emergency Rescue / Medical)
# -------------------------------------------------------------
AssistanceType = Literal["Rescue", "Medical Assistance", "Other"]
AssistanceStatus = Literal["Pending", "Acknowledged", "Dispatched", "Resolved", "Cancelled"]
SosClosureReason = Literal[
    "Duplicate report", "Already rescued", "Citizen safe", "False report", "Handled by another agency", "Other"
]


class AssistanceRequestCreate(BaseModel):
    request_type: AssistanceType = "Rescue"
    disaster_type: Optional[str] = None
    description: str = Field(min_length=1, max_length=5000)
    location: str = Field(min_length=1, max_length=1000)
    coordinates: Tuple[float, float]
    people_affected: int = Field(ge=0, default=1)
    media_urls: List[str] = Field(default_factory=list)
    reporter_contact: Optional[str] = Field(None, max_length=255)
    linked_incident_id: Optional[str] = None
    # When the citizen asked for help, if the phone queued the request offline.
    requested_at: Optional[datetime] = None
    # The phone's ID for this request: however many routes deliver it, it is one SOS.
    client_request_id: Optional[UUID] = None

    model_config = ConfigDict(populate_by_name=True)

    @field_validator("coordinates")
    @classmethod
    def valid_coordinates(cls, value: Tuple[float, float]) -> Tuple[float, float]:
        if not (-90 <= value[0] <= 90 and -180 <= value[1] <= 180):
            raise ValueError("Valid latitude and longitude are required")
        return value

    @model_validator(mode="before")
    @classmethod
    def _merge_lat_lng(cls, data: Any) -> Any:
        """Accept flat lat/lng (as the mobile sends) as a coordinates tuple."""
        if isinstance(data, dict) and "coordinates" not in data:
            lat = data.get("lat") if "lat" in data else data.get("latitude")
            lng = data.get("lng") if "lng" in data else data.get("longitude")
            if lat is not None and lng is not None:
                data = dict(data)
                data["coordinates"] = (lat, lng)
        return data


class AssistanceStatusUpdate(BaseModel):
    status: AssistanceStatus
    linked_incident_id: Optional[str] = Field(None, validation_alias=AliasChoices("linked_incident_id", "linkedIncidentId"))
    notes: Optional[str] = None
    closure_reason: Optional[SosClosureReason] = Field(None, validation_alias=AliasChoices("closure_reason", "closureReason"))

    model_config = ConfigDict(populate_by_name=True)


class AssistanceRequestResponse(BaseModel):
    id: str
    display_id: str
    request_type: AssistanceType = "Rescue"
    disaster_type: Optional[str] = None
    disaster_type_id: Optional[str] = None  # UUID FK — kept for completeness
    description: str
    location: str
    coordinates: Tuple[float, float]
    people_affected: int = 1
    media_urls: List[str] = Field(default_factory=list)
    reporter_contact: Optional[str] = None
    reported_by_user_id: Optional[str] = Field(None, alias="reporter_user_id")
    linked_incident_id: Optional[str] = None
    closure_reason: Optional[str] = None
    status: AssistanceStatus = "Pending"
    priority: Literal["Critical", "High", "Medium", "Low"] = "High"
    created_at: Optional[str] = None

    model_config = ConfigDict(populate_by_name=True, from_attributes=True)

    @model_validator(mode="before")
    @classmethod
    def _normalise(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        data = dict(data)
        if "lat" in data and "lng" in data and "coordinates" not in data:
            data["coordinates"] = (data.pop("lat"), data.pop("lng"))
        # Flatten disaster_types join result → disaster_type name string.
        dt_obj = data.get("disaster_types")
        if isinstance(dt_obj, dict) and not data.get("disaster_type"):
            data["disaster_type"] = dt_obj.get("name")
        data.pop("disaster_types", None)
        return data
