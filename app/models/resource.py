from typing import Optional
from pydantic import AliasChoices, BaseModel, ConfigDict, Field

from app.models.common import RequestStatus, SeverityLevel, StockStatus


# -------------------------------------------------------------
# Resource Inventory Schemas
# -------------------------------------------------------------
class ResourceItemBase(BaseModel):
    name: str
    category: str
    unit: str
    stockLevel: int = Field(validation_alias=AliasChoices("stock_level", "stockLevel"))
    minThreshold: int = Field(validation_alias=AliasChoices("min_threshold", "minThreshold"))
    warehouseId: Optional[str] = Field(
        default=None, validation_alias=AliasChoices("warehouse_id", "warehouseId")
    )
    warehouseLocation: Optional[str] = Field(
        default=None, validation_alias=AliasChoices("warehouse_location", "warehouseLocation")
    )
    status: StockStatus
    displayId: Optional[str] = Field(
        default=None, validation_alias=AliasChoices("display_id", "displayId")
    )

    model_config = ConfigDict(populate_by_name=True)


class ResourceItemCreate(ResourceItemBase):
    pass


class ResourceItemUpdate(BaseModel):
    name: Optional[str] = None
    category: Optional[str] = None
    unit: Optional[str] = None
    stockLevel: Optional[int] = Field(
        default=None, validation_alias=AliasChoices("stock_level", "stockLevel")
    )
    minThreshold: Optional[int] = Field(
        default=None, validation_alias=AliasChoices("min_threshold", "minThreshold")
    )
    warehouseId: Optional[str] = Field(
        default=None, validation_alias=AliasChoices("warehouse_id", "warehouseId")
    )
    warehouseLocation: Optional[str] = Field(
        default=None, validation_alias=AliasChoices("warehouse_location", "warehouseLocation")
    )
    status: Optional[StockStatus] = None
    displayId: Optional[str] = Field(
        default=None, validation_alias=AliasChoices("display_id", "displayId")
    )

    model_config = ConfigDict(populate_by_name=True)


class ResourceItemResponse(ResourceItemBase):
    id: str

    model_config = ConfigDict(populate_by_name=True, from_attributes=True)


# -------------------------------------------------------------
# Resource Request Schemas
# -------------------------------------------------------------
class ResourceRequestBase(BaseModel):
    requestUserId: Optional[str] = Field(
        default=None, validation_alias=AliasChoices("request_user_id", "requestUserId")
    )
    requestorName: Optional[str] = Field(
        default=None, validation_alias=AliasChoices("requestor_name", "requestorName")
    )
    agency: str
    district: str
    resourceCategory: str = Field(
        default="General",
        validation_alias=AliasChoices("resource_category", "resourceCategory"),
    )
    resourceItemId: Optional[str] = Field(
        default=None,
        validation_alias=AliasChoices("resource_item_id", "resourceItemId"),
    )
    itemRequested: str = Field(validation_alias=AliasChoices("item_requested", "itemRequested"))
    quantityRequested: int = Field(validation_alias=AliasChoices("quantity_requested", "quantityRequested"))
    unit: str
    urgency: SeverityLevel
    justification: str
    displayId: Optional[str] = Field(
        default=None, validation_alias=AliasChoices("display_id", "displayId")
    )
    approvedBy: Optional[str] = Field(
        default=None, validation_alias=AliasChoices("approved_by", "approvedBy")
    )
    approvedByUserId: Optional[str] = Field(
        default=None, validation_alias=AliasChoices("approved_by_user_id", "approvedByUserId")
    )
    rejectionReason: Optional[str] = Field(
        default=None, validation_alias=AliasChoices("rejection_reason", "rejectionReason")
    )

    model_config = ConfigDict(populate_by_name=True)


class ResourceRequestCreate(ResourceRequestBase):
    requestId: Optional[str] = Field(
        default=None, validation_alias=AliasChoices("request_id", "requestId")
    )


class ResourceApprovePayload(BaseModel):
    approver: Optional[str] = None
    approverUserId: Optional[str] = Field(
        default=None, validation_alias=AliasChoices("approver_user_id", "approverUserId")
    )

    model_config = ConfigDict(populate_by_name=True)


class ResourceRejectPayload(BaseModel):
    approver: Optional[str] = None
    approverUserId: Optional[str] = Field(
        default=None, validation_alias=AliasChoices("approver_user_id", "approverUserId")
    )
    rejectionReason: Optional[str] = Field(
        default=None, validation_alias=AliasChoices("rejection_reason", "rejectionReason")
    )

    model_config = ConfigDict(populate_by_name=True)


class ResourceRequestResponse(ResourceRequestBase):
    id: str
    requestId: str = Field(validation_alias=AliasChoices("request_id", "requestId"))
    status: RequestStatus
    timestamp: str
    created_at: Optional[str] = None

    model_config = ConfigDict(populate_by_name=True, from_attributes=True)
