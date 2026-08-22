from typing import Optional
from pydantic import BaseModel, ConfigDict, Field

from app.models.common import RequestStatus, SeverityLevel, StockStatus


# -------------------------------------------------------------
# Resource Inventory Schemas
# -------------------------------------------------------------
class ResourceItemBase(BaseModel):
    name: str
    category: str
    unit: str
    stockLevel: int = Field(validation_alias="stock_level")
    minThreshold: int = Field(validation_alias="min_threshold")
    warehouseLocation: str = Field(validation_alias="warehouse_location")
    status: StockStatus

    model_config = ConfigDict(populate_by_name=True)


class ResourceItemCreate(ResourceItemBase):
    pass


class ResourceItemUpdate(BaseModel):
    name: Optional[str] = None
    category: Optional[str] = None
    unit: Optional[str] = None
    stockLevel: Optional[int] = Field(default=None, validation_alias="stock_level")
    minThreshold: Optional[int] = Field(default=None, validation_alias="min_threshold")
    warehouseLocation: Optional[str] = Field(default=None, validation_alias="warehouse_location")
    status: Optional[StockStatus] = None

    model_config = ConfigDict(populate_by_name=True)


class ResourceItemResponse(ResourceItemBase):
    id: str


# -------------------------------------------------------------
# Resource Request Schemas
# -------------------------------------------------------------
class ResourceRequestBase(BaseModel):
    requestorName: str = Field(validation_alias="requestor_name")
    agency: str
    district: str
    resourceCategory: str = Field(validation_alias="resource_category")
    itemRequested: str = Field(validation_alias="item_requested")
    quantityRequested: int = Field(validation_alias="quantity_requested")
    unit: str
    urgency: SeverityLevel
    justification: str

    model_config = ConfigDict(populate_by_name=True)


class ResourceRequestCreate(ResourceRequestBase):
    pass


class ResourceRequestResponse(ResourceRequestBase):
    id: str
    requestId: str = Field(validation_alias="request_id")
    status: RequestStatus
    timestamp: str
    approvedBy: Optional[str] = Field(default=None, validation_alias="approved_by")
    created_at: Optional[str] = None

    model_config = ConfigDict(populate_by_name=True)
