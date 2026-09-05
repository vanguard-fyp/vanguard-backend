from typing import List, Literal, Optional
from pydantic import AliasChoices, BaseModel, ConfigDict, Field

from app.models.common import SeverityLevel


class AnnouncementBase(BaseModel):
    title: str
    category: Literal["Emergency Alert", "Evacuation Order", "Safety Announcement"]
    targetState: str = Field(validation_alias=AliasChoices("target_state", "targetState"))
    targetDistricts: List[str] = Field(validation_alias=AliasChoices("target_districts", "targetDistricts"))
    severity: SeverityLevel
    content: str
    channels: List[str]
    issuedBy: str = Field(validation_alias=AliasChoices("issued_by", "issuedBy"))
    displayId: Optional[str] = Field(
        default=None, validation_alias=AliasChoices("display_id", "displayId")
    )

    model_config = ConfigDict(populate_by_name=True)


class AnnouncementCreate(AnnouncementBase):
    pass


class AnnouncementUpdate(BaseModel):
    title: Optional[str] = None
    category: Optional[Literal["Emergency Alert", "Evacuation Order", "Safety Announcement"]] = None
    targetState: Optional[str] = Field(
        default=None, validation_alias=AliasChoices("target_state", "targetState")
    )
    targetDistricts: Optional[List[str]] = Field(
        default=None, validation_alias=AliasChoices("target_districts", "targetDistricts")
    )
    severity: Optional[SeverityLevel] = None
    content: Optional[str] = None
    channels: Optional[List[str]] = None
    active: Optional[bool] = None
    displayId: Optional[str] = Field(
        default=None, validation_alias=AliasChoices("display_id", "displayId")
    )

    model_config = ConfigDict(populate_by_name=True)


class AnnouncementResponse(AnnouncementBase):
    id: str
    timestamp: str
    active: bool
    created_at: Optional[str] = None

    model_config = ConfigDict(populate_by_name=True, from_attributes=True)
