from typing import Any, List, Literal, Optional, Tuple
from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.models.common import MissionStatus, SeverityLevel, TeamStatus


# -------------------------------------------------------------
# Rescue Team Schemas
# -------------------------------------------------------------
class RescueTeamBase(BaseModel):
    name: str
    agency: Literal["SMART", "BOMBA", "APM", "PDRM", "ATM"]
    personnelCount: int = Field(validation_alias="personnel_count")
    vehicles: List[str]
    currentLocation: str = Field(validation_alias="current_location")
    coordinates: Tuple[float, float]
    status: TeamStatus
    assignedIncidentId: Optional[str] = Field(default=None, validation_alias="assigned_incident_id")
    contactNumber: str = Field(validation_alias="contact_number")
    commander: str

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
    personnelCount: Optional[int] = Field(default=None, validation_alias="personnel_count")
    vehicles: Optional[List[str]] = None
    currentLocation: Optional[str] = Field(default=None, validation_alias="current_location")
    coordinates: Optional[Tuple[float, float]] = None
    status: Optional[TeamStatus] = None
    assignedIncidentId: Optional[str] = Field(default=None, validation_alias="assigned_incident_id")
    contactNumber: Optional[str] = Field(default=None, validation_alias="contact_number")
    commander: Optional[str] = None

    model_config = ConfigDict(populate_by_name=True)


class RescueTeamResponse(RescueTeamBase):
    id: str

    model_config = ConfigDict(populate_by_name=True, from_attributes=True)


# -------------------------------------------------------------
# Mission Schemas
# -------------------------------------------------------------
class MissionBase(BaseModel):
    title: str
    incidentId: str = Field(validation_alias="incident_id")
    incidentLocation: str = Field(validation_alias="incident_location")
    assignedTeamId: str = Field(validation_alias="assigned_team_id")
    teamName: str = Field(validation_alias="team_name")
    agency: str
    priority: SeverityLevel
    status: MissionStatus = "Pending"
    assignedTime: str = Field(validation_alias="assigned_time")
    estimatedCompletion: str = Field(validation_alias="estimated_completion")
    objective: str

    model_config = ConfigDict(populate_by_name=True)


class MissionCreate(BaseModel):
    title: str
    incidentId: str = Field(validation_alias="incident_id")
    incidentLocation: str = Field(validation_alias="incident_location")
    assignedTeamId: str = Field(validation_alias="assigned_team_id")
    teamName: str = Field(validation_alias="team_name")
    agency: str
    priority: SeverityLevel
    status: MissionStatus = "Pending"
    assignedTime: Optional[str] = Field(default=None, validation_alias="assigned_time")
    estimatedCompletion: Optional[str] = Field(default=None, validation_alias="estimated_completion")
    objective: str

    model_config = ConfigDict(populate_by_name=True)


class MissionUpdate(BaseModel):
    title: Optional[str] = None
    status: Optional[MissionStatus] = None
    priority: Optional[SeverityLevel] = None
    objective: Optional[str] = None
    estimatedCompletion: Optional[str] = Field(default=None, validation_alias="estimated_completion")

    model_config = ConfigDict(populate_by_name=True)


class MissionResponse(MissionBase):
    id: str
    created_at: Optional[str] = None

    model_config = ConfigDict(populate_by_name=True, from_attributes=True)
