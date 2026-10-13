from typing import Optional
from pydantic import BaseModel, ConfigDict


class WarehouseBase(BaseModel):
    name: str
    state: str
    district: str
    postcode: Optional[str] = None
    full_address: str
    lat: float
    lng: float
    contact_number: str

    model_config = ConfigDict(populate_by_name=True)


class WarehouseCreate(WarehouseBase):
    pass


class WarehouseUpdate(BaseModel):
    name: Optional[str] = None
    state: Optional[str] = None
    district: Optional[str] = None
    postcode: Optional[str] = None
    full_address: Optional[str] = None
    lat: Optional[float] = None
    lng: Optional[float] = None
    contact_number: Optional[str] = None

    model_config = ConfigDict(populate_by_name=True)


class WarehouseResponse(WarehouseBase):
    id: str
    created_at: Optional[str] = None
    updated_at: Optional[str] = None

    model_config = ConfigDict(populate_by_name=True, from_attributes=True)
