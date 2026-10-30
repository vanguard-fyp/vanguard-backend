from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

from app.models.common import RequestStatus, SeverityLevel, StockStatus


ResourceCategory = Literal['Food', 'Medical supplies', 'Rescue equipment', 'Vehicles', 'Emergency supplies', 'Other']


class ResourceItemBase(BaseModel):
    name: str
    category: ResourceCategory
    unit: str
    stock_level: int = Field(default=0, ge=0)
    min_threshold: int = Field(default=0, ge=0)
    warehouse_id: Optional[str] = None
    resource_type_id: Optional[str] = None
    status: Optional[StockStatus] = "Sufficient"
    # The resource type service generates a catalog ID when one is not supplied.
    display_id: Optional[str] = None

    model_config = ConfigDict(populate_by_name=True)


class ResourceItemCreate(ResourceItemBase):
    pass


class ResourceItemUpdate(BaseModel):
    name: Optional[str] = None
    category: Optional[ResourceCategory] = None
    unit: Optional[str] = None
    stock_level: Optional[int] = Field(default=None, ge=0)
    min_threshold: Optional[int] = Field(default=None, ge=0)
    warehouse_id: Optional[str] = None
    status: Optional[StockStatus] = None
    display_id: Optional[str] = None

    model_config = ConfigDict(populate_by_name=True)


class ResourceItemResponse(ResourceItemBase):
    id: str
    display_id: str

    model_config = ConfigDict(populate_by_name=True, from_attributes=True)


class ResourceRequestBase(BaseModel):
    requested_by_user_id: Optional[str] = None
    incident_id: Optional[str] = None
    agency: str
    district: str
    resource_type_id: Optional[str] = None
    warehouse_id: Optional[str] = None
    quantity_requested: int = Field(gt=0)
    unit: Optional[str] = "units"
    urgency: SeverityLevel
    justification: str
    display_id: Optional[str] = None
    approved_by_user_id: Optional[str] = None
    rejection_reason: Optional[str] = None
    # requisition = depot -> one incident (incident_id required);
    # replenishment = supplier -> depot (warehouse_id = receiving depot).
    request_type: Optional[Literal["requisition", "replenishment"]] = None
    supplier: Optional[str] = None

    model_config = ConfigDict(populate_by_name=True)


class ResourceRequestCreate(ResourceRequestBase):
    pass


class ResourceApprovePayload(BaseModel):
    approver: Optional[str] = None
    approver_user_id: Optional[str] = None
    warehouse_id: Optional[str] = None

    model_config = ConfigDict(populate_by_name=True)


class ResourceRejectPayload(BaseModel):
    approver: Optional[str] = None
    approver_user_id: Optional[str] = None
    rejection_reason: Optional[str] = None

    model_config = ConfigDict(populate_by_name=True)


class ResourceRequestResponse(ResourceRequestBase):
    id: str
    display_id: str
    status: RequestStatus
    requested_at: Optional[str] = None
    updated_at: Optional[str] = None
    requested_by_name: Optional[str] = None
    approved_by_name: Optional[str] = None
    item_requested: Optional[str] = None
    warehouse_name: Optional[str] = None
    incident_display_id: Optional[str] = None
    incident_title: Optional[str] = None
    approved_at: Optional[str] = None
    dispatched_at: Optional[str] = None
    delivered_at: Optional[str] = None

    model_config = ConfigDict(populate_by_name=True, from_attributes=True)
