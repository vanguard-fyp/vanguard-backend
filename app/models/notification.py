from typing import Literal, Optional
from pydantic import BaseModel, ConfigDict

NotificationType = Literal["critical", "high", "warning", "info", "success"]
NotificationCategory = Literal["Incident", "Mission", "Resource", "System", "Advisory"]
NotificationChannel = Literal["in_app", "push"]
NotificationDeliveryStatus = Literal["sent", "failed", "pending"]


class NotificationBase(BaseModel):
    user_id: Optional[str] = None
    related_announcement_id: Optional[str] = None
    title: str
    message: str
    type: NotificationType
    category: NotificationCategory = "System"
    channel: NotificationChannel = "in_app"
    delivery_status: NotificationDeliveryStatus = "sent"
    link: Optional[str] = None
    is_read: bool = False

    model_config = ConfigDict(populate_by_name=True)


class NotificationCreate(NotificationBase):
    pass


class NotificationUpdate(BaseModel):
    is_read: Optional[bool] = None

    model_config = ConfigDict(populate_by_name=True)


class NotificationResponse(NotificationBase):
    id: str
    created_at: str

    model_config = ConfigDict(populate_by_name=True, from_attributes=True)
