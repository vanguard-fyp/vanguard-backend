"""Read-only intelligence / operations tools for the agent (data owned by app services).

Each function reads through the owning service and returns plain dicts. None of
them writes anything.
"""

from __future__ import annotations

from typing import Any

_LIVE_MISSION_STATUSES = ("Pending", "In Progress")


def get_hazard_predictions(limit: int = 20) -> list[dict[str, Any]]:
    """Current active early-warning predictions (forecast watch, haze, GDACS)."""
    from app.services.intelligence.prediction_service import list_current

    return list_current(limit=limit)


def get_prediction_scan_status() -> dict[str, Any]:
    """Whether a scan is running and which data sources answered in the last scan."""
    from app.services.intelligence.prediction_service import scan_status

    return scan_status()


def get_wider_events() -> list[dict[str, Any]]:
    """Related active incidents grouped into wider events (combined priority, suggested level)."""
    from app.services.intelligence.events import list_events

    return list_events()


def get_latest_assessments(incident_ids: list[str]) -> dict[str, dict[str, Any]]:
    """Latest usable AI assessment per incident id."""
    from app.services.base import require_supabase
    from app.services.intelligence import repository as repo

    latest = repo.latest_usable_for_incidents(require_supabase(), [str(i) for i in incident_ids])
    return {k: v for k, v in latest.items() if v.get("status") in repo.USABLE_STATUSES}


def get_active_missions() -> list[dict[str, Any]]:
    """Rescue missions that are pending or in progress, with teams and incident."""
    from app.services.mission.mission_service import list_missions

    return [m for m in list_missions() if m.get("status") in _LIVE_MISSION_STATUSES]


def get_recent_announcements(limit: int = 5) -> list[dict[str, Any]]:
    """Most recent active public broadcasts."""
    from app.services.announcement.announcement_service import list_announcements_page

    rows, _ = list_announcements_page(limit=limit, offset=0, active=True, sort="latest")
    return list(rows)


__all__ = [
    "get_active_missions",
    "get_hazard_predictions",
    "get_latest_assessments",
    "get_prediction_scan_status",
    "get_recent_announcements",
    "get_wider_events",
]
