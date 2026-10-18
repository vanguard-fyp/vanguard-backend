import time
from typing import Any, Dict, List, Optional

from app.core.logger import logger
from app.services.base import require_supabase

_TASKS_CACHE: Dict[str, tuple[float, List[Dict[str, Any]]]] = {}
TASKS_CACHE_TTL_SECONDS = 45.0


def get_today_focus_tasks(current_user: Optional[Dict[str, Any]] = None, force_refresh: bool = False) -> List[Dict[str, Any]]:
    """
    Generate dynamic, intelligent 'Today's Priority Task List' for the logged-in officer/admin
    by analyzing real-time incidents, sensor breaches, resource deficits, and SAR missions.
    Results are cached in-memory for 45 seconds to keep login / dashboard renders fast.
    """
    user_role = (current_user or {}).get("role", "Disaster Management Officer")
    now = time.time()

    if not force_refresh and user_role in _TASKS_CACHE:
        cached_at, cached_tasks = _TASKS_CACHE[user_role]
        if now - cached_at < TASKS_CACHE_TTL_SECONDS:
            return [dict(t) for t in cached_tasks]

    supabase = require_supabase()
    tasks: List[Dict[str, Any]] = []

    try:
        # 1. Fetch active incidents (only columns needed)
        inc_res = (
            supabase.table("incidents")
            .select("id, display_id, title, status, severity, district, state, affected_population")
            .neq("status", "Resolved")
            .neq("status", "Rejected")
            .execute()
        )
        active_incidents = inc_res.data or []

        # Find unverified incidents
        unverified = [i for i in active_incidents if i.get("status") == "Unverified"]
        for inc in unverified[:2]:
            display_id = inc.get("display_id") or inc.get("id", "")[:8].upper()
            tasks.append({
                "id": f"task-verify-{inc.get('id')}",
                "category": "Incident Verification",
                "priority": "Critical" if inc.get("severity") in ("Critical", "High") else "Medium",
                "title": f"Review & Verify: {inc.get('title')}",
                "description": f"New report at {inc.get('district', '')}, {inc.get('state', '')}. Ground triage required before resource dispatch.",
                "actionLabel": "Review Incident",
                "link": f"/situational/incidents/{inc.get('id')}",
                "displayId": display_id,
                "badge": "Unverified Report",
                "icon": "alert-triangle",
                "dueTime": "Immediate (T+15m)",
            })

        # Find high/critical responding incidents
        critical_active = [i for i in active_incidents if i.get("severity") == "Critical" and i.get("status") != "Unverified"]
        for inc in critical_active[:2]:
            display_id = inc.get("display_id") or inc.get("id", "")[:8].upper()
            tasks.append({
                "id": f"task-contain-{inc.get('id')}",
                "category": "Emergency Containment",
                "priority": "Critical",
                "title": f"Level 3 Command: {inc.get('title')}",
                "description": f"Affected population: ~{inc.get('affected_population', 0):,} people in {inc.get('district', '')}. Ensure multi-agency barrier & evacuation corridors.",
                "actionLabel": "Track in Intelligence",
                "link": "/situational/intelligence",
                "displayId": display_id,
                "badge": "Critical Inundation",
                "icon": "shield-alert",
                "dueTime": "Today",
            })

        # 2. Fetch pending resource requests (from refined schema)
        req_res = (
            supabase.table("resource_requests")
            .select("*, resource_types(name, unit), warehouses(name)")
            .eq("status", "Pending Approval")
            .order("requested_at", desc=True)
            .limit(2)
            .execute()
        )
        pending_requests = req_res.data or []
        for req in pending_requests:
            rt = req.get("resource_types") or {}
            wh = req.get("warehouses") or {}
            item_name = rt.get("name") or "Emergency Resources"
            unit = rt.get("unit") or "units"
            qty = req.get("quantity_requested", 0)
            agency = req.get("agency") or "Field Agency"
            district = req.get("district") or "Affected Sector"
            urgency = req.get("urgency", "High")
            display_id = req.get("display_id") or "REQ-ALERT"
            wh_name = wh.get("name") or "Central Warehouse"

            tasks.append({
                "id": f"task-req-{req.get('id')}",
                "category": "Resource Request Approval",
                "priority": "Critical" if urgency == "Critical" else ("High" if urgency == "High" else "Medium"),
                "title": f"Approve Requisition: {item_name}",
                "description": f"{agency} requested {qty} {unit} for {district} ({wh_name}). Urgency: {urgency}. Justification: {req.get('justification', 'Urgent relief deployment')[:80]}",
                "actionLabel": "Review & Dispatch",
                "link": "/response/resources",
                "displayId": display_id,
                "badge": f"{urgency} Urgency",
                "icon": "package",
                "dueTime": "Immediate Review" if urgency == "Critical" else "Within 2 Hours",
            })

        # If fewer than 2 requests, supplement with low/critical warehouse inventory items
        if len(pending_requests) < 2:
            inv_res = (
                supabase.table("warehouse_inventory")
                .select("*, resource_types(name, unit, display_id), warehouses(name)")
                .in_("status", ["Critical", "Low Stock"])
                .limit(2 - len(pending_requests))
                .execute()
            )
            for inv in (inv_res.data or []):
                rt = inv.get("resource_types") or {}
                wh = inv.get("warehouses") or {}
                item_name = rt.get("name") or "Supplies"
                unit = rt.get("unit") or "units"
                wh_name = wh.get("name") or "Central Depot"
                status = inv.get("status", "Low Stock")
                tasks.append({
                    "id": f"task-stock-{inv.get('id')}",
                    "category": "Logistics & Resupply",
                    "priority": "High" if status == "Critical" else "Medium",
                    "title": f"Restock Requisition: {item_name}",
                    "description": f"Depot {wh_name} level at {inv.get('stock_level', 0)} {unit} (Threshold: {inv.get('min_threshold', 0)}).",
                    "actionLabel": "Open Logistics Depot",
                    "link": "/response/resources",
                    "displayId": rt.get("display_id") or "RES-ALERT",
                    "badge": status,
                    "icon": "package",
                    "dueTime": "Within 2 Hours",
                })

        # 3. Fetch active rescue missions
        mis_res = (
            supabase.table("missions")
            .select("id, display_id, title, status, objective")
            .eq("status", "In Progress")
            .execute()
        )
        active_missions = mis_res.data or []
        for m in active_missions[:1]:
            tasks.append({
                "id": f"task-mission-{m.get('id')}",
                "category": "SAR Squad Monitoring",
                "priority": "High",
                # missions rows carry no team / location columns; use what the row has.
                "title": f"Monitor mission: {m.get('title') or m.get('display_id') or 'in progress'}",
                "description": (
                    f"{m.get('display_id') or 'Mission'} in progress"
                    + (f". Objective: {str(m.get('objective'))[:100]}" if m.get("objective") else ".")
                ),
                "actionLabel": "View Rescue Ops",
                "link": "/response/rescue",
                "displayId": m.get("display_id") or "MIS-ACTIVE",
                "badge": "In Progress",
                "icon": "radio",
                "dueTime": "Active Operation",
            })

    except Exception as e:
        logger.warning(f"Error compiling copilot tasks from DB: {e}")

    tasks.extend(_intelligence_tasks(supabase))

    # Sort tasks: Critical first, then High, then Medium
    priority_weight = {"Critical": 0, "High": 1, "Medium": 2, "Low": 3}
    tasks.sort(key=lambda t: priority_weight.get(t.get("priority", "Medium"), 4))
    result = tasks[:8]
    _TASKS_CACHE[user_role] = (now, result)
    return result


def _score_priority(score: Any) -> str:
    s = float(score or 0)
    return "Critical" if s >= 80 else ("High" if s >= 65 else "Medium")


def _intelligence_tasks(supabase: Any) -> List[Dict[str, Any]]:
    """Early warnings, under-declared wider events and possible false alarms (each source optional)."""
    tasks: List[Dict[str, Any]] = []
    try:
        from app.services.intelligence.prediction_service import list_current

        for p in sorted(list_current(limit=20), key=lambda r: -(r.get("hazard_score") or 0))[:2]:
            when = p.get("projected_within_hours")
            where = ", ".join(x for x in (p.get("district"), p.get("state")) if x)
            tasks.append({
                "id": f"task-predict-{p.get('id')}",
                "category": "Early Warning",
                "priority": _score_priority(p.get("hazard_score")),
                "title": f"Review forecast: {p.get('hazard_type') or 'Hazard'} in {where or 'unknown area'}",
                "description": (
                    f"Predicted {'now' if when == 0 else f'within ~{when:g} h' if isinstance(when, (int, float)) else 'soon'}"
                    f" · hazard score {p.get('hazard_score')}/100. Forecast, not a confirmed incident — confirm before acting."
                ),
                "actionLabel": "Review prediction",
                "link": "/situational/incidents",
                "displayId": str(p.get("prediction_key") or "PREDICTION"),
                "badge": "Forecast",
                "icon": "alert-triangle",
                "dueTime": "Before it arrives",
            })
    except Exception as e:  # noqa: BLE001
        logger.warning(f"copilot tasks: predictions unavailable: {e}")
    try:
        from app.services.intelligence.events import list_events

        for ev in [e for e in list_events() if e.get("under_declared")][:1]:
            tasks.append({
                "id": f"task-event-{ev.get('id')}",
                "category": "Wider Event",
                "priority": "Critical" if str(ev.get("suggested_level", "")).startswith("Level 3") else "High",
                "title": f"Review level: {ev.get('title')}",
                "description": (
                    f"{ev.get('incident_count')} related incidents in {', '.join(ev.get('states') or [])}. "
                    f"Declared {ev.get('declared_level') or 'no level'}; spread suggests {ev.get('suggested_level')}."
                ),
                "actionLabel": "Open Intelligence",
                "link": "/situational/intelligence",
                "displayId": f"{ev.get('incident_count')} incidents",
                "badge": "Under-declared",
                "icon": "shield-alert",
                "dueTime": "Today",
            })
    except Exception as e:  # noqa: BLE001
        logger.warning(f"copilot tasks: wider events unavailable: {e}")
    try:
        from app.services.intelligence import repository as repo

        active = (
            supabase.table("incidents").select("id, display_id, title")
            .neq("status", "Resolved").neq("status", "Rejected").neq("status", "Archived").execute()
        ).data or []
        latest = repo.latest_usable_for_incidents(supabase, [str(i["id"]) for i in active])
        flagged = [i for i in active if ((latest.get(str(i["id"])) or {}).get("credibility") or {}).get("verdict") == "Possibly false"]
        for inc in flagged[:1]:
            tasks.append({
                "id": f"task-falsealarm-{inc.get('id')}",
                "category": "Evidence Check",
                "priority": "High",
                "title": f"Possible false alarm: {inc.get('title')}",
                "description": "Independent data does not support this report. Confirm on scene before committing resources.",
                "actionLabel": "Review Incident",
                "link": f"/situational/incidents/{inc.get('id')}",
                "displayId": inc.get("display_id") or str(inc.get("id"))[:8].upper(),
                "badge": "Evidence does not support",
                "icon": "alert-triangle",
                "dueTime": "Before dispatch",
            })
    except Exception as e:  # noqa: BLE001
        logger.warning(f"copilot tasks: evidence checks unavailable: {e}")
    return tasks
