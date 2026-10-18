"""Rescue team reads for the agent (owned by rescue_team_service)."""

from __future__ import annotations

from typing import Any

from app.services import rescue_team_service


def get_teams(status: str | None = None) -> list[dict[str, Any]]:
    """rescue_teams rows, optionally filtered by status."""
    return rescue_team_service.get_teams(status)


def get_deployable_teams() -> list[dict[str, Any]]:
    """Eligible teams with spare personnel, annotated with capacity fields.

    Uses the authoritative capacity rule (capacity_service), so a team that is
    partly committed to another mission is still a candidate for its remaining
    personnel, and an Off-Duty / inactive / fully committed team is not.
    Returns [] on any read failure (never raises).
    """
    return rescue_team_service.get_deployable_teams()


__all__ = ["get_teams", "get_deployable_teams"]
