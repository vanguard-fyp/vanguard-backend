"""Incident reads for the agent (owned by incident_service)."""

from __future__ import annotations

from typing import Any

from app.services import incident_service


def get_incidents(filters: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """Incidents with simple equality filters (status/severity/district/state)."""
    return incident_service.get_incidents_filtered(filters)


__all__ = ["get_incidents"]
