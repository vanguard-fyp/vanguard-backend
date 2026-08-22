from typing import List, Literal, Optional
from pydantic import BaseModel, ConfigDict, Field

from app.models.common import SeverityLevel


class AnnouncementBase(BaseModel):
    title: str
    category: Literal["Emergency Alert", "Evacuation Order", "Safety Announcement"]
    targetState: str = Field(validation_alias="target_state")
    targetDistricts: List[str] = Field(validation_alias="target_districts")
    severity: SeverityLevel
    content: str
    channels: List[str]
    issuedBy: str = Field(validation_alias="issued_by")

    model_config = ConfigDict(populate_by_name=True)


class AnnouncementCreate(AnnouncementBase):
    pass


class AnnouncementUpdate(BaseModel):
    title: Optional[str] = None
    category: Optional[Literal["Emergency Alert", "Evacuation Order", "Safety Announcement"]] = None
    targetState: Optional[str] = Field(default=None, validation_alias="target_state")
    targetDistricts: Optional[List[str]] = Field(default=None, validation_alias="target_districts")
    severity: Optional[SeverityLevel] = None
    content: Optional[str] = None
    channels: Optional[List[str]] = None
    active: Optional[bool] = None

    model_config = ConfigDict(populate_by_name=True)


class AnnouncementResponse(AnnouncementBase):
    id: str
    timestamp: str
    active: bool
    created_at: Optional[str] = None

    model_config = ConfigDict(populate_by_name=True)
