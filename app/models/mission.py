from typing import Any, List, Literal, Optional, Tuple
from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.models.common import MissionStatus, SeverityLevel, TeamStatus


# -------------------------------------------------------------
# Rescue Team Schemas
# -------------------------------------------------------------
class RescueTeamBase(BaseModel):
    name: str
    agency: Literal["SMART", "BOMBA", "APM", "PDRM", "ATM"]
    personnel_count: int
    vehicles: List[str] = Field(default_factory=list)
    equipment: List[str] = Field(default_factory=list)
    current_location: str
    coordinates: Tuple[float, float]
    status: TeamStatus
    contact_number: str = ""
    commander: str
    specialization: Optional[str] = None
    # Assigned by the service when a team is registered.
    display_id: Optional[str] = None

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
    personnel_count: Optional[int] = None
    vehicles: Optional[List[str]] = None
    equipment: Optional[List[str]] = None
    current_location: Optional[str] = None
    coordinates: Optional[Tuple[float, float]] = None
    status: Optional[TeamStatus] = None
    contact_number: Optional[str] = None
    commander: Optional[str] = None
    specialization: Optional[str] = None
    display_id: Optional[str] = None

    model_config = ConfigDict(populate_by_name=True)


class RescueTeamResponse(RescueTeamBase):
    id: str
    display_id: str

    model_config = ConfigDict(populate_by_name=True, from_attributes=True)


# -------------------------------------------------------------
# Mission Schemas
# -------------------------------------------------------------
class MissionBase(BaseModel):
    title: str
    incident_id: str
    priority: SeverityLevel
    status: MissionStatus = "Pending"
    estimated_completion: str = ""
    actual_completion: Optional[str] = None
    objective: str
    # Assigned by the service when a mission is dispatched.
    display_id: Optional[str] = None

    model_config = ConfigDict(populate_by_name=True)


class MissionCreate(MissionBase):
    # A mission can be assigned to multiple teams.  Keep the single-team field
    # while clients migrate from the original payload shape.
    team_ids: List[str] = Field(default_factory=list)
    assigned_team_id: Optional[str] = None


class MissionUpdate(BaseModel):
    title: Optional[str] = None
    status: Optional[MissionStatus] = None
    priority: Optional[SeverityLevel] = None
    objective: Optional[str] = None
    estimated_completion: Optional[str] = None
    actual_completion: Optional[str] = None
    display_id: Optional[str] = None
    team_ids: Optional[List[str]] = None
    assigned_team_id: Optional[str] = None

    model_config = ConfigDict(populate_by_name=True)


class MissionResponse(MissionBase):
    id: str
    display_id: str
    created_at: Optional[str] = None
    updated_at: Optional[str] = None
    team_ids: List[str] = Field(default_factory=list)
    assigned_team_id: Optional[str] = None
    team_name: Optional[str] = None
    agency: Optional[str] = None
    incident_title: Optional[str] = None
    incident_location: Optional[str] = None

    model_config = ConfigDict(populate_by_name=True, from_attributes=True)
