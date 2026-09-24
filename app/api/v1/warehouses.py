from typing import List
from fastapi import APIRouter, status

from app.models.warehouse import WarehouseCreate, WarehouseResponse, WarehouseUpdate
from app.services import warehouse_service

router = APIRouter(prefix="/warehouses", tags=["Warehouses"])


@router.get("", response_model=List[WarehouseResponse])
def get_warehouses() -> List[WarehouseResponse]:
    """Retrieve all strategic emergency relief warehouses and depots."""
    items = warehouse_service.list_warehouses()
    return [WarehouseResponse.model_validate(w) for w in items]


@router.get("/{warehouse_id}", response_model=WarehouseResponse)
def get_warehouse(warehouse_id: str) -> WarehouseResponse:
    """Fetch details of a single strategic warehouse."""
    item = warehouse_service.get_warehouse(warehouse_id)
    return WarehouseResponse.model_validate(item)


@router.post("", response_model=WarehouseResponse, status_code=status.HTTP_201_CREATED)
def create_warehouse(payload: WarehouseCreate) -> WarehouseResponse:
    """Register a new relief depot / warehouse."""
    created = warehouse_service.create_warehouse(payload)
    return WarehouseResponse.model_validate(created)


@router.patch("/{warehouse_id}", response_model=WarehouseResponse)
def update_warehouse(warehouse_id: str, payload: WarehouseUpdate) -> WarehouseResponse:
    """Update details of a relief warehouse."""
    updated = warehouse_service.update_warehouse(warehouse_id, payload)
    return WarehouseResponse.model_validate(updated)


@router.delete("/{warehouse_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_warehouse(warehouse_id: str) -> None:
    """Delete a warehouse."""
    warehouse_service.delete_warehouse(warehouse_id)
    return None
