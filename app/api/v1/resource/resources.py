from typing import Any, Dict, List, Optional, Union, cast

from fastapi import APIRouter, Depends, Query, status

from app.core.security import get_current_user, require_approver, require_permission
from app.models.common.common import DEFAULT_PAGE_LIMIT, MAX_PAGE_LIMIT, Page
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
from app.services.resource import advisory_service

router = APIRouter(prefix="/resources", tags=["Resource Management & Inventory"])


# ─── Inventory Catalog ────────────────────────────────────────────────────────

@router.get("/inventory", response_model=Union[List[ResourceItemResponse], Page[ResourceItemResponse]])
def get_inventory(
    paginated: bool = Query(False),
    warehouse_id: Optional[str] = Query(None),
    stock_status: Optional[str] = Query(None, alias="status"),
    search: Optional[str] = Query(None, max_length=100),
    category: Optional[str] = Query(None),
    limit: int = Query(DEFAULT_PAGE_LIMIT, ge=1, le=MAX_PAGE_LIMIT),
    offset: int = Query(0, ge=0),
    current_user: Dict[str, Any] = Depends(get_current_user),
) -> Union[List[ResourceItemResponse], Page[ResourceItemResponse]]:
    """Stock levels across warehouses. ``paginated=true`` returns a server-side page."""
    if paginated:
        rows, total = resource_service.list_inventory_page(
            limit=limit, offset=offset, warehouse_id=warehouse_id, status_filter=stock_status,
            search=search, category=category,
        )
        return Page[ResourceItemResponse](
            items=[ResourceItemResponse.model_validate(r) for r in rows], total=total, limit=limit, offset=offset
        )
    return [ResourceItemResponse.model_validate(item) for item in resource_service.list_inventory()]


@router.get("/inventory/advisory", response_model=Dict[str, Any])
def get_stock_advisory(
    warehouse_id: Optional[str] = Query(None),
    explain: bool = Query(False, description="Also generate the (cached) LLM explanation"),
    current_user: Dict[str, Any] = Depends(require_permission("VIEW_ALL")),
) -> Dict[str, Any]:
    """AI Inventory Analytics: deterministic stock-risk findings (shortfall, surplus,
    transfer options, stale records). The LLM explanation runs only with ``explain=true``."""
    return advisory_service.get_stock_advisory(warehouse_id, explain=explain)


@router.post("/inventory", response_model=ResourceItemResponse, status_code=status.HTTP_201_CREATED)
def create_inventory_item(
    payload: ResourceItemCreate,
    current_user: Dict[str, Any] = Depends(require_permission("DISPATCH_RESOURCES")),
) -> ResourceItemResponse:
    """Add a new inventory stock item into a depot."""
    return ResourceItemResponse.model_validate(resource_service.create_inventory_item(payload))


@router.patch("/inventory/{item_id}", response_model=ResourceItemResponse)
def update_inventory_item(
    item_id: str,
    payload: ResourceItemUpdate,
    current_user: Dict[str, Any] = Depends(require_permission("DISPATCH_RESOURCES")),
) -> ResourceItemResponse:
    """Update stock levels or min threshold of an inventory item."""
    return ResourceItemResponse.model_validate(resource_service.update_inventory_item(item_id, payload))


@router.delete("/inventory/{item_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_inventory_item(
    item_id: str,
    current_user: Dict[str, Any] = Depends(require_permission("DISPATCH_RESOURCES")),
) -> None:
    """Remove an inventory item from depot tracking."""
    resource_service.delete_inventory_item(item_id)
    return None


# ─── Resource Requests ────────────────────────────────────────────────────────

@router.get("/requests", response_model=Union[List[ResourceRequestResponse], Page[ResourceRequestResponse]])
def list_resource_requests(
    paginated: bool = Query(False),
    request_status: Optional[str] = Query(None, alias="status"),
    exclude_status: Optional[str] = Query(None, description="Every status except this one (e.g. processed history)"),
    resource_type_id: Optional[str] = Query(None),
    limit: int = Query(DEFAULT_PAGE_LIMIT, ge=1, le=MAX_PAGE_LIMIT),
    offset: int = Query(0, ge=0),
    current_user: Dict[str, Any] = Depends(get_current_user),
) -> Union[List[ResourceRequestResponse], Page[ResourceRequestResponse]]:
    """Resource requests (newest first). ``paginated=true`` returns a server-side page."""
    if paginated:
        rows, total = resource_service.list_resource_requests_page(
            limit=limit, offset=offset, status_filter=request_status,
            exclude_status=exclude_status, resource_type_id=resource_type_id,
        )
        return Page[ResourceRequestResponse](
            items=[ResourceRequestResponse.model_validate(r) for r in rows], total=total, limit=limit, offset=offset
        )
    return [ResourceRequestResponse.model_validate(req) for req in resource_service.list_resource_requests()]


@router.post("/requests", response_model=ResourceRequestResponse, status_code=status.HTTP_201_CREATED)
def create_resource_request(
    payload: ResourceRequestCreate,
    current_user: Dict[str, Any] = Depends(get_current_user),
) -> ResourceRequestResponse:
    """Submit a new emergency relief resource request."""
    if current_user.get("auth_source") != "dev_fallback" and current_user.get("id"):
        payload.requested_by_user_id = str(current_user["id"])  # type: ignore[attr-defined]
    return ResourceRequestResponse.model_validate(
        resource_service.create_resource_request(payload, actor=current_user)
    )


@router.get("/requests/{request_id}/recommendation", response_model=Dict[str, Any])
def get_request_recommendation(
    request_id: str,
    current_user: Dict[str, Any] = Depends(require_permission("VIEW_ALL")),
) -> Dict[str, Any]:
    """AI allocation recommendation for one request (decision, quantity, constraints,
    alternatives, reasons). Deterministic, no language-model call. Advisory only."""
    return advisory_service.get_request_recommendation(request_id)


@router.post("/requests/{request_id}/recommendation/explain", response_model=Dict[str, Any])
def explain_request_recommendation(
    request_id: str,
    current_user: Dict[str, Any] = Depends(require_permission("VIEW_ALL")),
) -> Dict[str, Any]:
    """Officer-requested LLM wording of the recommendation. Cached per stock situation,
    so repeated clicks do not call the model again."""
    rec = advisory_service.get_request_recommendation(request_id, explain=True)
    return cast(Dict[str, Any], rec["explanation"])


@router.post("/requests/{request_id}/approve", response_model=ResourceRequestResponse)
def approve_resource_request(
    request_id: str,
    payload: Optional[ResourceApprovePayload] = None,
    current_user: Dict[str, Any] = Depends(require_approver("APPROVE_RESOURCES")),
) -> ResourceRequestResponse:
    """Approve (commit) an allocation. The approver is the authenticated user; any
    approver name/id in the body or headers is ignored. Stock is re-validated and
    deducted atomically (optimistic concurrency) at this moment."""
    approved = resource_service.approve_resource_request(
        request_id,
        approver_name=current_user.get("name"),
        approver_user_id=str(current_user["id"]),
        warehouse_id=payload.warehouse_id if payload else None,
        actor=current_user,
    )
    return ResourceRequestResponse.model_validate(approved)


@router.post("/requests/{request_id}/reject", response_model=ResourceRequestResponse)
def reject_resource_request(
    request_id: str,
    payload: Optional[ResourceRejectPayload] = None,
    current_user: Dict[str, Any] = Depends(require_approver("APPROVE_RESOURCES")),
) -> ResourceRequestResponse:
    """Reject a requisition (approver from the authenticated user)."""
    rejected = resource_service.reject_resource_request(
        request_id,
        approver_name=current_user.get("name"),
        approver_user_id=str(current_user["id"]),
        rejection_reason=payload.rejection_reason if payload else None,
        actor=current_user,
    )
    return ResourceRequestResponse.model_validate(rejected)


@router.patch("/requests/{request_id}/status", response_model=ResourceRequestResponse)
def update_resource_request_status(
    request_id: str,
    status: str,
    current_user: Dict[str, Any] = Depends(require_permission("DISPATCH_RESOURCES")),
) -> ResourceRequestResponse:
    """Advance an approved request one step: Approved -> Dispatched -> Delivered.

    Approval/rejection use their own endpoints. Delivering a replenishment adds
    the received quantity to the warehouse stock."""
    return ResourceRequestResponse.model_validate(
        resource_service.advance_resource_request(request_id, status, actor=current_user)
    )


@router.delete("/requests/{request_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_resource_request(
    request_id: str,
    current_user: Dict[str, Any] = Depends(require_permission("APPROVE_RESOURCES")),
) -> None:
    """Delete a resource request."""
    resource_service.delete_resource_request(request_id)
    return None
