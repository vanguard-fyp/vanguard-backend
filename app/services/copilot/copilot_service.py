from typing import Any, Dict, List, Optional

from app.core.logger import logger
from app.services.base import require_supabase


def get_today_focus_tasks(current_user: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
    """
    Generate dynamic, intelligent 'Today's Priority Task List' for the logged-in officer/admin
    by analyzing real-time incidents, sensor breaches, resource deficits, and SAR missions.
    """
    supabase = require_supabase()
    tasks: List[Dict[str, Any]] = []
    user_role = (current_user or {}).get("role", "Disaster Management Officer")

    try:
        # 1. Fetch active incidents
        inc_res = supabase.table("incidents").select("*").neq("status", "Resolved").neq("status", "Rejected").execute()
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
        mis_res = supabase.table("missions").select("*").eq("status", "In Progress").execute()
        active_missions = mis_res.data or []
        for m in active_missions[:1]:
            tasks.append({
                "id": f"task-mission-{m.get('id')}",
                "category": "SAR Squad Monitoring",
                "priority": "High",
                "title": f"Monitor SAR Extraction: {m.get('team_name')}",
                "description": f"Mission: {m.get('title')} at {m.get('incident_location')}. Objective: {m.get('objective', '')[:80]}...",
                "actionLabel": "View Rescue Ops",
                "link": "/response/rescue",
                "displayId": m.get("display_id") or "MIS-ACTIVE",
                "badge": "In Progress",
                "icon": "radio",
                "dueTime": "Active Operation",
            })

    except Exception as e:
        logger.warning(f"Error compiling copilot tasks from DB: {e}")

    # Sort tasks: Critical first, then High, then Medium
    priority_weight = {"Critical": 0, "High": 1, "Medium": 2, "Low": 3}
    tasks.sort(key=lambda t: priority_weight.get(t.get("priority", "Medium"), 4))
    return tasks[:6]
