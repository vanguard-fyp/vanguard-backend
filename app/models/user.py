from typing import Literal, Optional
from pydantic import BaseModel, ConfigDict

from app.models.common import UserRole


class UserCreate(BaseModel):
    name: str
    email: str
    phone_number: Optional[str] = None
    agency: str
    role: UserRole
    status: Literal["Active", "Inactive"] = "Active"

    model_config = ConfigDict(populate_by_name=True)


class UserUpdate(BaseModel):
    name: Optional[str] = None
    email: Optional[str] = None
    phone_number: Optional[str] = None
    agency: Optional[str] = None
    role: Optional[UserRole] = None
    status: Optional[Literal["Active", "Inactive"]] = None
    avatar_url: Optional[str] = None

    model_config = ConfigDict(populate_by_name=True)


class UserResponse(BaseModel):
    id: str
    name: str
    email: str
    phone_number: Optional[str] = None
    agency: Optional[str] = None
    role: UserRole
    status: Literal["Active", "Inactive"]
    avatar_url: Optional[str] = None
    created_at: Optional[str] = None
    updated_at: Optional[str] = None
    # last_active is not a DB column on users; it is injected by the auth/service
    # layer as a UI convenience field and retained here for frontend compatibility.
    last_active: str = "Never"

    model_config = ConfigDict(populate_by_name=True, from_attributes=True)
