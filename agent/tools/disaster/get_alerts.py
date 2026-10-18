"""Global GDACS alert reads for the agent (via gdacs_service, agent-only feed)."""

from __future__ import annotations

from typing import Any

from app.core.logger import logger


def get_active_alerts() -> list[dict[str, Any]]:
    """Current global GDACS alerts (via gdacs_service, with its in-memory cache)."""
    try:
        from app.services.gdacs_service import get_live_global_disasters

        alerts: list[dict[str, Any]] = get_live_global_disasters()
        return list(alerts or [])
    except Exception as exc:  # noqa: BLE001 - tool must never raise to callers
        logger.warning(f"Failed to read GDACS active alerts: {exc}")
        return []


__all__ = ["get_active_alerts"]
