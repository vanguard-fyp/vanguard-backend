"""Warehouse inventory reads for the agent (owned by resource_service)."""

from __future__ import annotations

from typing import Any

from app.services import resource_service


def get_inventory(resource_type_id: str, warehouse_id: str | None = None) -> dict[str, Any] | None:
    """warehouse_inventory row for a resource type (at a warehouse), or None."""
    return resource_service.get_inventory_row(resource_type_id, warehouse_id=warehouse_id)


def get_low_inventory(statuses: tuple[str, ...] = ("Critical", "Low Stock")) -> list[dict[str, Any]]:
    """warehouse_inventory rows whose generated status is low/critical."""
    return resource_service.get_low_inventory(statuses)


__all__ = ["get_inventory", "get_low_inventory"]
