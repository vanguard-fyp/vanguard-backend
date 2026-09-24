from typing import Optional
from pydantic import AliasChoices, BaseModel, ConfigDict, Field


class WarehouseBase(BaseModel):
    name: str
    state: str
    district: str
    fullAddress: str = Field(validation_alias=AliasChoices("full_address", "fullAddress"))
    lat: float
    lng: float
    contactNumber: str = Field(validation_alias=AliasChoices("contact_number", "contactNumber"))
    capacityStatus: str = Field(
        default="Operational", validation_alias=AliasChoices("capacity_status", "capacityStatus")
    )

    model_config = ConfigDict(populate_by_name=True)


class WarehouseCreate(WarehouseBase):
    pass


class WarehouseUpdate(BaseModel):
    name: Optional[str] = None
    state: Optional[str] = None
    district: Optional[str] = None
    fullAddress: Optional[str] = Field(
        default=None, validation_alias=AliasChoices("full_address", "fullAddress")
    )
    lat: Optional[float] = None
    lng: Optional[float] = None
    contactNumber: Optional[str] = Field(
        default=None, validation_alias=AliasChoices("contact_number", "contactNumber")
    )
    capacityStatus: Optional[str] = Field(
        default=None, validation_alias=AliasChoices("capacity_status", "capacityStatus")
    )

    model_config = ConfigDict(populate_by_name=True)


class WarehouseResponse(WarehouseBase):
    id: str
    created_at: Optional[str] = None
    updated_at: Optional[str] = None

    model_config = ConfigDict(populate_by_name=True, from_attributes=True)
