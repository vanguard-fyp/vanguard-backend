"""Resource node 4: ``get_incident_priority`` (code; optional DB read).

When the request carries an ``incident_id``, reads the associated incident and
stores its priority (``ai_priority_score`` when present, else ``priority``) in
``state['incident_priority']`` so the downstream recommendation can weigh
request urgency against the incident's assessed priority (Req 4.1d).

When no incident is associated, or the incident cannot be read, the priority is
left as ``None`` and the pipeline continues; a missing priority is not fatal.
"""

from __future__ import annotations

from typing import Any

from agent.state.resource_state import ResourceState
from agent.tools import disaster
from app.core.logger import logger


def _as_optional_int(value: object) -> int | None:
    """Coerce ``value`` to an int, else ``None``."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value) if value == int(value) else None
    if isinstance(value, str):
        try:
            return int(value.strip())
        except (ValueError, TypeError):
            return None
    return None


def get_incident_priority(state: ResourceState) -> ResourceState:
    """Retrieve the associated incident's priority, if any (Req 4.1d).

    Args:
        state: Resource state carrying an optional ``incident_id``.

    Returns:
        The same ``state`` with ``incident_priority`` set to an int, or ``None``
        when no incident is associated or it cannot be read.
    """
    if state.get("abort"):
        state.setdefault("incident_priority", None)
        return state

    incident_id = state.get("incident_id")
    if not incident_id:
        state["incident_priority"] = None
        return state

    priority: int | None = None
    try:
        incidents = disaster.get_incidents()
    except Exception as exc:  # noqa: BLE001 — priority is optional; unreadable means unknown
        logger.warning("get_incident_priority: incidents unavailable: %s", exc)
        incidents = list[dict[str, Any]]()
    for incident in incidents:
        if str(incident.get("id")) == str(incident_id):
            priority = _as_optional_int(
                incident.get("ai_priority_score")
            )
            if priority is None:
                priority = _as_optional_int(incident.get("priority"))
            break

    state["incident_priority"] = priority
    return state


__all__ = ["get_incident_priority"]
