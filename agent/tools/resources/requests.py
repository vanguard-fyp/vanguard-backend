"""Resource request reads for the agent (owned by resource_service)."""

from __future__ import annotations

from typing import Any

from app.services import resource_service


def get_requests(resource_type_id: str, status: str | None = None) -> list[dict[str, Any]]:
    """resource_requests for a resource type, optionally filtered by status."""
    return resource_service.get_requests_for_type(resource_type_id, status)


def get_pending_requests(status: str = "Pending Approval") -> list[dict[str, Any]]:
    """Pending resource_requests across all types (resource_types joined)."""
    return resource_service.get_pending_requests(status)


__all__ = ["get_requests", "get_pending_requests"]
