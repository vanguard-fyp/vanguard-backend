from typing import Any, Dict, List, Union
from fastapi import APIRouter, Depends, Query, status

from app.core.security import get_current_user, require_permission
from app.models.common.common import DEFAULT_PAGE_LIMIT, MAX_PAGE_LIMIT, Page

from app.core.logger import logger
from app.models.warehouse import WarehouseCreate, WarehouseResponse, WarehouseUpdate
from app.services import warehouse_service

router = APIRouter(prefix="/warehouses", tags=["Warehouses"])


@router.get("", response_model=Union[List[WarehouseResponse], Page[WarehouseResponse]])
def get_warehouses(
    paginated: bool = Query(False),
    limit: int = Query(DEFAULT_PAGE_LIMIT, ge=1, le=MAX_PAGE_LIMIT),
    offset: int = Query(0, ge=0),
    current_user: Dict[str, Any] = Depends(get_current_user),
) -> Union[List[WarehouseResponse], Page[WarehouseResponse]]:
    """Relief warehouses and depots. ``paginated=true`` returns a page envelope."""
    items = [WarehouseResponse.model_validate(w) for w in warehouse_service.list_warehouses()]
    if paginated:
        from app.services.pagination import slice_page

        window, total = slice_page(items, limit, offset)
        return Page[WarehouseResponse](items=window, total=total, limit=limit, offset=offset)
    return items


@router.get("/{warehouse_id}", response_model=WarehouseResponse)
def get_warehouse(
    warehouse_id: str, current_user: Dict[str, Any] = Depends(require_permission("VIEW_ALL"))
) -> WarehouseResponse:
    """Fetch details of a single strategic warehouse."""
    item = warehouse_service.get_warehouse(warehouse_id)
    return WarehouseResponse.model_validate(item)


@router.post("", response_model=WarehouseResponse, status_code=status.HTTP_201_CREATED)
def create_warehouse(payload: WarehouseCreate, current_user: Dict[str, Any] = Depends(require_permission("DISPATCH_RESOURCES"))) -> WarehouseResponse:
    """Register a new relief depot / warehouse."""
    logger.info("Creating warehouse")
    created = warehouse_service.create_warehouse(payload)
    return WarehouseResponse.model_validate(created)


@router.patch("/{warehouse_id}", response_model=WarehouseResponse)
def update_warehouse(warehouse_id: str, payload: WarehouseUpdate, current_user: Dict[str, Any] = Depends(require_permission("DISPATCH_RESOURCES"))) -> WarehouseResponse:
    """Update details of a relief warehouse."""
    logger.info(f"Updating warehouse {warehouse_id}")
    updated = warehouse_service.update_warehouse(warehouse_id, payload)
    return WarehouseResponse.model_validate(updated)


@router.delete("/{warehouse_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_warehouse(warehouse_id: str, current_user: Dict[str, Any] = Depends(require_permission("DISPATCH_RESOURCES"))) -> None:
    """Delete a warehouse."""
    logger.info(f"Deleting warehouse {warehouse_id}")
    warehouse_service.delete_warehouse(warehouse_id)
    return None
