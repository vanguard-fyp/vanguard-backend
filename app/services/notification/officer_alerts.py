"""In-app notifications for officers, raised by events in the system.

Each event goes to the officers who can act on it (by permission), or to the
one officer it concerns (the requester of a resource request). Sending a
notification never fails the action that caused it: problems are logged.
"""
from __future__ import annotations

import uuid
from typing import Any, Dict, Iterable, List, Optional

from app.core.logger import logger
from app.core.security import ROLE_PERMISSIONS
from app.services.base import get_myr_now_iso, require_supabase

# Where each kind of alert opens in the web app.
LINK_INCIDENTS = "/situational/incidents"
LINK_RESCUE = "/response/rescue"
LINK_RESOURCES = "/response/resources"
LINK_INTELLIGENCE = "/situational/intelligence"

_LEVEL_TYPE = {"Critical": "critical", "High": "high", "Medium": "warning", "Low": "info"}


def level_type(level: Optional[str]) -> str:
    """Notification type for a severity / urgency / priority word."""
    return _LEVEL_TYPE.get(str(level or ""), "info")


def _roles_with(permission: str) -> List[str]:
    return [role for role, perms in ROLE_PERMISSIONS.items() if permission in perms or "SUPERADMIN" in perms]


def _officer_ids(permission: str) -> List[str]:
    """Active users whose role grants the permission."""
    supabase = require_supabase()
    rows = (
        supabase.table("users").select("id, status").in_("role", _roles_with(permission)).execute()
    ).data or []
    return [str(r["id"]) for r in rows if r.get("id") and (r.get("status") or "Active") == "Active"]


def _insert(user_ids: Iterable[str], *, title: str, message: str, type_: str, category: str, link: Optional[str]) -> int:
    now = get_myr_now_iso()  # Malaysia time, like every other timestamp
    rows: List[Dict[str, Any]] = [
        {
            "id": str(uuid.uuid4()),
            "user_id": uid,
            "title": title[:200],
            "message": message[:600],
            "type": type_,
            "category": category,
            "channel": "in_app",
            "delivery_status": "sent",
            "link": link,
            "is_read": False,
            "created_at": now,
        }
        for uid in dict.fromkeys(user_ids)  # unique, order kept
        if uid
    ]
    if not rows:
        return 0
    require_supabase().table("notifications").insert(rows).execute()
    return len(rows)


def notify_officers(
    permission: str,
    *,
    title: str,
    message: str,
    type_: str = "info",
    category: str = "System",
    link: Optional[str] = None,
    exclude_user_id: Optional[str] = None,
) -> int:
    """Notify every active officer who holds ``permission`` (except the one who acted)."""
    try:
        ids = [i for i in _officer_ids(permission) if i != str(exclude_user_id or "")]
        return _insert(ids, title=title, message=message, type_=type_, category=category, link=link)
    except Exception as exc:  # noqa: BLE001 - an alert must never break the action
        logger.warning("officer notification not sent (%s): %s", title, exc)
        return 0


def notify_user(
    user_id: Optional[str],
    *,
    title: str,
    message: str,
    type_: str = "info",
    category: str = "System",
    link: Optional[str] = None,
    exclude_user_id: Optional[str] = None,
) -> int:
    """Notify one officer, unless they are the one who acted."""
    if not user_id or str(user_id) == str(exclude_user_id or ""):
        return 0
    try:
        return _insert([str(user_id)], title=title, message=message, type_=type_, category=category, link=link)
    except Exception as exc:  # noqa: BLE001
        logger.warning("notification to %s not sent (%s): %s", user_id, title, exc)
        return 0
