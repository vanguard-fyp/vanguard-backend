from typing import Literal, Optional
from pydantic import BaseModel, ConfigDict, Field

from app.models.common import UserRole


class UserCreate(BaseModel):
    name: str
    email: str
    agency: str
    role: UserRole
    status: Literal["Active", "Inactive"] = "Active"


class UserUpdate(BaseModel):
    name: Optional[str] = None
    email: Optional[str] = None
    agency: Optional[str] = None
    role: Optional[UserRole] = None
    status: Optional[Literal["Active", "Inactive"]] = None

    model_config = ConfigDict(populate_by_name=True)


class UserResponse(BaseModel):
    id: str
    name: str
    email: str
    agency: str
    role: UserRole
    status: Literal["Active", "Inactive"]
    lastActive: str = Field(validation_alias="last_active")

    model_config = ConfigDict(populate_by_name=True)
