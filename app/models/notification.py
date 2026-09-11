from typing import Literal, Optional
from pydantic import AliasChoices, BaseModel, ConfigDict, Field

NotificationType = Literal["critical", "high", "warning", "info", "success"]
NotificationCategory = Literal["Incident", "Mission", "Resource", "System", "Advisory"]


class NotificationBase(BaseModel):
    title: str
    message: str
    type: NotificationType
    category: NotificationCategory = "System"
    link: Optional[str] = None
    isRead: bool = Field(default=False, validation_alias=AliasChoices("is_read", "isRead"))

    model_config = ConfigDict(populate_by_name=True)


class NotificationCreate(NotificationBase):
    pass


class NotificationUpdate(BaseModel):
    isRead: Optional[bool] = Field(default=None, validation_alias=AliasChoices("is_read", "isRead"))

    model_config = ConfigDict(populate_by_name=True)


class NotificationResponse(NotificationBase):
    id: str
    createdAt: str = Field(validation_alias=AliasChoices("created_at", "createdAt"))

    model_config = ConfigDict(populate_by_name=True, from_attributes=True)
