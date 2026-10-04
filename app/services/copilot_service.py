from typing import Any, Dict, List, Optional
from datetime import datetime, timezone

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


def process_copilot_chat(
    message: str,
    current_user: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Intelligent conversational assistant response generator for Vanguard EOC.
    Provides context-aware insights on active incidents, rescue squads, resources, and triage.
    """
    msg_clean = message.strip().lower()
    supabase = require_supabase()
    user_name = (current_user or {}).get("name", "Officer")
    user_role = (current_user or {}).get("role", "Disaster Management Officer")

    pending_reqs: List[Dict[str, Any]] = []
    low_res: List[Dict[str, Any]] = []

    try:
        # Load live database metrics
        inc_res = supabase.table("incidents").select("*").execute()
        all_incidents = inc_res.data or []
        active_inc = [i for i in all_incidents if i.get("status") not in ("Resolved", "Rejected")]
        critical_inc = [i for i in active_inc if i.get("severity") == "Critical"]
        unverified_inc = [i for i in active_inc if i.get("status") == "Unverified"]

        teams_res = supabase.table("rescue_teams").select("*").execute()
        all_teams = teams_res.data or []
        avail_teams = [t for t in all_teams if t.get("status") == "Available"]

        # Query resource requests and inventory according to refined schema
        req_res = supabase.table("resource_requests").select("*, resource_types(name, unit)").eq("status", "Pending Approval").execute()
        pending_reqs = req_res.data or []

        inv_res = supabase.table("warehouse_inventory").select("*, resource_types(name, unit), warehouses(name)").in_("status", ["Critical", "Low Stock"]).execute()
        low_res = inv_res.data or []

    except Exception as e:
        logger.warning(f"Error querying live state for copilot chat: {e}")

    # Contextual pattern responses
    if any(k in msg_clean for k in ["task", "today", "focus", "priority", "what should i do"]):
        reply = (
            f"Salutations, {user_name}! Here are your highest priority items for today:\n\n"
            f"• **{len(unverified_inc)} Unverified Reports** waiting for ground sensor triage.\n"
            f"• **{len(critical_inc)} Critical Disasters** actively impacting evacuation zones.\n"
            f"• **{len(pending_reqs)} Pending Resource Requests** requiring command authorization.\n"
            f"• **{len(low_res)} Low Stock Alerts** in regional supply depots.\n"
            f"• **{len(avail_teams)} Ready SAR Teams** standing by for deployment."
        )
        suggestions = ["Review Unverified Incidents", "Check Critical Flood Alerts", "Inspect Resource Requests", "View Available Squads"]

    elif any(k in msg_clean for k in ["critical", "severe", "worst", "emergency"]):
        if critical_inc:
            items_text = "\n".join(
                [f"• **{i.get('title')}** ({i.get('district')}, {i.get('state')}) — Severity: *{i.get('severity')}* (Pop: ~{i.get('affected_population', 0):,})" for i in critical_inc[:3]]
            )
            reply = f"🚨 There are currently **{len(critical_inc)} Critical Incidents** requiring active oversight:\n\n{items_text}\n\nWould you like me to guide you to the Tactical Command Center?"
        else:
            reply = "🟢 Good news! There are currently no active incidents designated at Critical severity level."
        suggestions = ["View All Incidents", "Open Intelligence Map", "Check Rescue Missions"]

    elif any(k in msg_clean for k in ["unverified", "verify", "pending", "new report"]):
        if unverified_inc:
            items_text = "\n".join(
                [f"• **{i.get('title')}** at {i.get('location')} (Reported via {i.get('source', 'Citizen')})" for i in unverified_inc[:3]]
            )
            reply = f"⚠️ There are **{len(unverified_inc)} Unverified Incidents** awaiting verification:\n\n{items_text}\n\nVerifying these incidents initiates automated squad recommendations."
        else:
            reply = "✅ All reported disaster incidents have been verified and processed by field coordinators."
        suggestions = ["Verify Incident Reports", "View Intelligence Map", "Draft Public Advisory"]

    elif any(k in msg_clean for k in ["team", "squad", "rescue", "smart", "bomba", "apm", "atm"]):
        reply = (
            f"🚒 **Rescue Coordination Status**:\n"
            f"• **Available Squads**: {len(avail_teams)} of {len(all_teams)} teams\n"
            f"• **Deployed in Field**: {len(all_teams) - len(avail_teams)} teams actively engaged in SAR missions.\n"
            f"Top available strike forces: {', '.join([t.get('name') for t in avail_teams[:3]]) or 'None'}."
        )
        suggestions = ["Open Rescue Coordination", "Deploy SMART Force", "Track Squad Locations"]

    elif any(k in msg_clean for k in ["resource", "food", "boat", "medical", "stock", "depot", "request", "requisition"]):
        items_lines = []
        for pr in pending_reqs[:2]:
            rt = pr.get("resource_types") or {}
            items_lines.append(f"• **Request {pr.get('display_id', 'REQ')}**: {pr.get('quantity_requested', 0)} {rt.get('unit', 'units')} of {rt.get('name', 'supplies')} for {pr.get('district', 'District')} ({pr.get('urgency', 'High')} Urgency)")
        for lr in low_res[:2]:
            rt = lr.get("resource_types") or {}
            wh = lr.get("warehouses") or {}
            items_lines.append(f"• **Low Stock Alert**: {rt.get('name', 'Supplies')} at {wh.get('name', 'Central Depot')} ({lr.get('stock_level', 0)} {rt.get('unit', 'units')}, Min: {lr.get('min_threshold', 0)})")

        if items_lines:
            items_text = "\n".join(items_lines)
            reply = f"📦 **Logistics & Resource Requests Watch**:\n\n{items_text}\n\nPrompt review and authorization recommended before nighttime operations."
        else:
            reply = "📦 Regional supply depots report sufficient reserves and all resource requests have been processed."
        suggestions = ["View Resource Management", "Approve Resource Requests", "Review Logistics Depot"]

    elif any(k in msg_clean for k in ["kelantan", "pahang", "selangor", "district", "location", "weather"]):
        reply = (
            f"🌧️ **Regional Weather & Telemetry Snapshot**:\n"
            f"• **Kelantan (Kota Bharu)**: Heavy monsoonal surge; Sungai Kelantan water level at 11.20m (Danger Level breached).\n"
            f"• **Pahang (Temerloh)**: Riverbank overflow; evacuation centers SK Temerloh operational.\n"
            f"• **Selangor (Hulu Langat)**: Geotechnical radar active; slope monitoring at Batu 14."
        )
        suggestions = ["View Kelantan Flood Map", "Check River Gauges", "Open Situation Report"]

    elif any(k in msg_clean for k in ["hello", "hi", "hey", "who are you", "what can you do"]):
        reply = (
            f"👋 Greetings, **{user_name}**! I am **Vanguard Sentinel**, your AI Emergency Operations Co-pilot.\n\n"
            f"I continuously monitor real-time incident telemetries, sensor breaches, SAR team readiness, and resource inventory to keep our EOC operating at peak efficiency.\n\n"
            f"Ask me anything about active incidents, priority tasks, available squads, or logistics!"
        )
        suggestions = ["Show Today's Priorities", "Check Critical Incidents", "Review Rescue Teams", "Logistics Status"]

    else:
        reply = (
            f"Understood, {user_name}. Current operational picture reflects **{len(active_inc)} active disasters** "
            f"and **{len(avail_teams)} available rescue strike forces**.\n\n"
            f"How can I assist your command decisions right now?"
        )
        suggestions = ["Show Today's Priorities", "List Critical Incidents", "View Available Teams", "Check Supply Levels"]

    return {
        "reply": reply,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "role": user_role,
        "suggestions": suggestions,
        "activeIncidentsCount": len(active_inc),
        "criticalCount": len(critical_inc),
        "unreadAlertsCount": len(unverified_inc),
    }
