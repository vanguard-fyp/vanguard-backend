from typing import Any, List, Literal, Optional, Tuple
from pydantic import AliasChoices, BaseModel, ConfigDict, Field, model_validator

from app.models.common import MissionStatus, SeverityLevel, TeamStatus


# -------------------------------------------------------------
# Rescue Team Schemas
# -------------------------------------------------------------
class RescueTeamBase(BaseModel):
    name: str
    agency: Literal["SMART", "BOMBA", "APM", "PDRM", "ATM"]
    personnelCount: int = Field(validation_alias=AliasChoices("personnel_count", "personnelCount"))
    vehicles: List[str] = Field(default_factory=list, validation_alias=AliasChoices("vehicles", "vehicles"))
    equipment: List[str] = Field(default_factory=list, validation_alias=AliasChoices("equipment", "equipment"))
    currentLocation: str = Field(validation_alias=AliasChoices("current_location", "currentLocation"))
    coordinates: Tuple[float, float]
    status: TeamStatus
    assignedIncidentId: Optional[str] = Field(
        default=None, validation_alias=AliasChoices("assigned_incident_id", "assignedIncidentId")
    )
    contactNumber: str = Field(
        default="",
        validation_alias=AliasChoices("contact_number", "contactNumber", "commanderContact"),
    )
    commander: str
    specialization: Optional[str] = None
    displayId: Optional[str] = Field(
        default=None, validation_alias=AliasChoices("display_id", "displayId")
    )

    model_config = ConfigDict(populate_by_name=True)

    @model_validator(mode="before")
    @classmethod
    def _merge_lat_lng(cls, data: Any) -> Any:
        """Convert Supabase lat/lng columns into the coordinates tuple."""
        if isinstance(data, dict) and "lat" in data and "lng" in data and "coordinates" not in data:
            data = dict(data)
            data["coordinates"] = (data.pop("lat"), data.pop("lng"))
        return data


class RescueTeamCreate(RescueTeamBase):
    pass


class RescueTeamUpdate(BaseModel):
    name: Optional[str] = None
    agency: Optional[Literal["SMART", "BOMBA", "APM", "PDRM", "ATM"]] = None
    personnelCount: Optional[int] = Field(
        default=None, validation_alias=AliasChoices("personnel_count", "personnelCount")
    )
    vehicles: Optional[List[str]] = None
    equipment: Optional[List[str]] = None
    currentLocation: Optional[str] = Field(
        default=None, validation_alias=AliasChoices("current_location", "currentLocation")
    )
    coordinates: Optional[Tuple[float, float]] = None
    status: Optional[TeamStatus] = None
    assignedIncidentId: Optional[str] = Field(
        default=None, validation_alias=AliasChoices("assigned_incident_id", "assignedIncidentId")
    )
    contactNumber: Optional[str] = Field(
        default=None, validation_alias=AliasChoices("contact_number", "contactNumber")
    )
    commander: Optional[str] = None
    specialization: Optional[str] = None
    displayId: Optional[str] = Field(
        default=None, validation_alias=AliasChoices("display_id", "displayId")
    )

    model_config = ConfigDict(populate_by_name=True)


class RescueTeamResponse(RescueTeamBase):
    id: str

    model_config = ConfigDict(populate_by_name=True, from_attributes=True)


# -------------------------------------------------------------
# Mission Schemas
# -------------------------------------------------------------
class MissionBase(BaseModel):
    title: str
    incidentId: str = Field(validation_alias=AliasChoices("incident_id", "incidentId"))
    incidentLocation: str = Field(validation_alias=AliasChoices("incident_location", "incidentLocation"))
    assignedTeamId: str = Field(validation_alias=AliasChoices("assigned_team_id", "assignedTeamId"))
    teamName: str = Field(validation_alias=AliasChoices("team_name", "teamName"))
    agency: str
    priority: SeverityLevel
    status: MissionStatus = "Pending"
    assignedTime: str = Field(validation_alias=AliasChoices("assigned_time", "assignedTime"))
    estimatedCompletion: str = Field(validation_alias=AliasChoices("estimated_completion", "estimatedCompletion"))
    objective: str
    displayId: Optional[str] = Field(
        default=None, validation_alias=AliasChoices("display_id", "displayId")
    )

    model_config = ConfigDict(populate_by_name=True)


class MissionCreate(BaseModel):
    title: str
    incidentId: str = Field(validation_alias=AliasChoices("incident_id", "incidentId"))
    incidentLocation: str = Field(validation_alias=AliasChoices("incident_location", "incidentLocation"))
    assignedTeamId: str = Field(validation_alias=AliasChoices("assigned_team_id", "assignedTeamId"))
    teamName: str = Field(validation_alias=AliasChoices("team_name", "teamName"))
    agency: str
    priority: SeverityLevel
    status: MissionStatus = "Pending"
    assignedTime: Optional[str] = Field(
        default=None, validation_alias=AliasChoices("assigned_time", "assignedTime")
    )
    estimatedCompletion: Optional[str] = Field(
        default=None, validation_alias=AliasChoices("estimated_completion", "estimatedCompletion")
    )
    objective: str
    displayId: Optional[str] = Field(
        default=None, validation_alias=AliasChoices("display_id", "displayId")
    )

    model_config = ConfigDict(populate_by_name=True)


class MissionUpdate(BaseModel):
    title: Optional[str] = None
    status: Optional[MissionStatus] = None
    priority: Optional[SeverityLevel] = None
    objective: Optional[str] = None
    estimatedCompletion: Optional[str] = Field(
        default=None, validation_alias=AliasChoices("estimated_completion", "estimatedCompletion")
    )
    displayId: Optional[str] = Field(
        default=None, validation_alias=AliasChoices("display_id", "displayId")
    )

    model_config = ConfigDict(populate_by_name=True)


class MissionResponse(MissionBase):
    id: str
    created_at: Optional[str] = None

    model_config = ConfigDict(populate_by_name=True, from_attributes=True)
