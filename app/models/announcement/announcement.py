from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel, ConfigDict

from app.models.common import SeverityLevel


AnnouncementTargetType = Literal["State", "District", "Radius"]
AnnouncementCategory = Literal["Emergency Alert", "Evacuation Order", "Safety Announcement"]


class AnnouncementBase(BaseModel):
    title: str
    category: AnnouncementCategory
    target_type: AnnouncementTargetType = "District"
    target_state: Optional[str] = None
    target_districts: List[str] = []
    lat: Optional[float] = None
    lng: Optional[float] = None
    radius_km: Optional[float] = None
    severity: SeverityLevel
    content: str
    issued_by_user_id: Optional[str] = None
    display_id: Optional[str] = None

    model_config = ConfigDict(populate_by_name=True)


class AnnouncementCreate(AnnouncementBase):
    # Queue a push to citizens' phones in the target area (not stored on the row).
    notify_citizens: bool = True


class AnnouncementUpdate(BaseModel):
    title: Optional[str] = None
    category: Optional[AnnouncementCategory] = None
    target_type: Optional[AnnouncementTargetType] = None
    target_state: Optional[str] = None
    target_districts: Optional[List[str]] = None
    lat: Optional[float] = None
    lng: Optional[float] = None
    radius_km: Optional[float] = None
    severity: Optional[SeverityLevel] = None
    content: Optional[str] = None
    issued_by_user_id: Optional[str] = None
    active: Optional[bool] = None
    expires_at: Optional[str] = None
    display_id: Optional[str] = None
    # Push this update to citizens again ("Update: ..."). Off by default so edits do not spam.
    notify_citizens: bool = False

    model_config = ConfigDict(populate_by_name=True)


class AnnouncementResponse(AnnouncementBase):
    id: str
    display_id: str
    active: bool = True
    issued_at: str = ""
    expires_at: Optional[str] = None
    created_at: Optional[str] = None
    # Enriched at query time — resolved from issued_by_user_id → users.name
    issued_by: Optional[str] = None
    # Set on create/update when a citizen push was queued: {id, status, mode}
    push_job: Optional[Dict[str, Any]] = None

    model_config = ConfigDict(populate_by_name=True, from_attributes=True)
