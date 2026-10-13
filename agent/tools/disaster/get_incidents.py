"""Incident reads for the agent (owned by incident_service)."""

from __future__ import annotations

from app.services import incident_service


def get_incidents(filters: dict | None = None) -> list[dict]:
    """Incidents with simple equality filters (status/severity/district/state)."""
    return incident_service.get_incidents_filtered(filters)


__all__ = ["get_incidents"]
