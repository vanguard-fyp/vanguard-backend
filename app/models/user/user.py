import re
from typing import Literal, Optional
from pydantic import BaseModel, ConfigDict, field_validator

from app.models.common import UserRole


def _require_phone(value: Optional[str]) -> Optional[str]:
    """A phone number, when given, must be a real one (never blank)."""
    if value is None:
        return None
    if len(re.sub(r"\D", "", value)) < 9:
        raise ValueError("A valid phone number is required")
    return value.strip()


class UserCreate(BaseModel):
    name: str
    email: str
    phone_number: str
    agency: str
    role: UserRole
    status: Literal["Active", "Inactive"] = "Active"
    avatar_url: Optional[str] = None

    model_config = ConfigDict(populate_by_name=True)

    _phone = field_validator("phone_number")(_require_phone)


class UserUpdate(BaseModel):
    name: Optional[str] = None
    email: Optional[str] = None
    phone_number: Optional[str] = None
    agency: Optional[str] = None
    role: Optional[UserRole] = None
    status: Optional[Literal["Active", "Inactive"]] = None
    avatar_url: Optional[str] = None

    model_config = ConfigDict(populate_by_name=True)

    _phone = field_validator("phone_number")(_require_phone)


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
