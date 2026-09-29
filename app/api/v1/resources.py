from typing import List, Optional
from fastapi import APIRouter, Header, status

from app.models.resource import (
    ResourceApprovePayload,
    ResourceItemCreate,
    ResourceItemResponse,
    ResourceItemUpdate,
    ResourceRejectPayload,
    ResourceRequestCreate,
    ResourceRequestResponse,
)
from app.services import resource_service

router = APIRouter(prefix="/resources", tags=["Resource Management & Inventory"])


# ─── Inventory Catalog ────────────────────────────────────────────────────────

@router.get("/inventory", response_model=List[ResourceItemResponse])
def get_inventory() -> List[ResourceItemResponse]:
    """Retrieve current emergency relief stock levels across central depots and warehouses."""
    items = resource_service.list_inventory()
    return [ResourceItemResponse.model_validate(item) for item in items]


@router.post("/inventory", response_model=ResourceItemResponse, status_code=status.HTTP_201_CREATED)
def create_inventory_item(payload: ResourceItemCreate) -> ResourceItemResponse:
    """Add a new inventory stock item into central depot."""
    created = resource_service.create_inventory_item(payload)
    return ResourceItemResponse.model_validate(created)


@router.patch("/inventory/{item_id}", response_model=ResourceItemResponse)
def update_inventory_item(item_id: str, payload: ResourceItemUpdate) -> ResourceItemResponse:
    """Update stock levels or min threshold of an inventory item."""
    updated = resource_service.update_inventory_item(item_id, payload)
    return ResourceItemResponse.model_validate(updated)


@router.delete("/inventory/{item_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_inventory_item(item_id: str) -> None:
    """Remove an inventory item from depot tracking."""
    resource_service.delete_inventory_item(item_id)
    return None


# ─── Resource Requests ────────────────────────────────────────────────────────

@router.get("/requests", response_model=List[ResourceRequestResponse])
def list_resource_requests() -> List[ResourceRequestResponse]:
    """Retrieve all resource and aid requests submitted by districts and shelters."""
    requests = resource_service.list_resource_requests()
    return [ResourceRequestResponse.model_validate(req) for req in requests]


@router.post("/requests", response_model=ResourceRequestResponse, status_code=status.HTTP_201_CREATED)
def create_resource_request(payload: ResourceRequestCreate) -> ResourceRequestResponse:
    """Submit a new emergency relief resource request."""
    created = resource_service.create_resource_request(payload)
    return ResourceRequestResponse.model_validate(created)


@router.post("/requests/{request_id}/approve", response_model=ResourceRequestResponse)
def approve_resource_request(
    request_id: str,
    payload: Optional[ResourceApprovePayload] = None,
    x_approver_name: Optional[str] = Header(None, alias="X-Approver-Name"),
) -> ResourceRequestResponse:
    """Approve an emergency resource requisition."""
    approver = (payload.approver if payload and payload.approver else None) or x_approver_name
    approver_id = payload.approver_user_id if payload else None
    approved = resource_service.approve_resource_request(
        request_id, approver_name=approver, approver_user_id=approver_id
    )
    return ResourceRequestResponse.model_validate(approved)


@router.post("/requests/{request_id}/reject", response_model=ResourceRequestResponse)
def reject_resource_request(
    request_id: str,
    payload: Optional[ResourceRejectPayload] = None,
    x_approver_name: Optional[str] = Header(None, alias="X-Approver-Name"),
) -> ResourceRequestResponse:
    """Reject an emergency resource requisition."""
    approver = (payload.approver if payload and payload.approver else None) or x_approver_name
    approver_id = payload.approver_user_id if payload else None
    reason = payload.rejection_reason if payload else None
    rejected = resource_service.reject_resource_request(
        request_id, approver_name=approver, approver_user_id=approver_id, rejection_reason=reason
    )
    return ResourceRequestResponse.model_validate(rejected)


@router.patch("/requests/{request_id}/status", response_model=ResourceRequestResponse)
def update_resource_request_status(
    request_id: str,
    status: str,
) -> ResourceRequestResponse:
    """Update status of a resource request (e.g. Dispatched, Delivered)."""
    updated = resource_service.update_resource_request_status(request_id, status)
    return ResourceRequestResponse.model_validate(updated)


@router.delete("/requests/{request_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_resource_request(request_id: str) -> None:
    """Delete a resource request."""
    resource_service.delete_resource_request(request_id)
    return None
