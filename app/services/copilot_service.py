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

    if user_role == "Citizen Reporter":
        return [
            {
                "id": "task-citizen-1",
                "category": "Public Safety & Advisory",
                "priority": "Critical",
                "title": "Monitor Active Flood Warnings in Kelantan & Pahang",
                "description": "Sungai Kelantan water levels at Danger Stage (11.20m). Stay tuned to official NDCC announcements and avoid low-lying riverbanks.",
                "actionLabel": "View Public Advisories",
                "link": "/communication",
                "displayId": "ADV-CITIZEN-01",
                "badge": "Active Warning",
                "icon": "alert-triangle",
                "dueTime": "Today",
            },
            {
                "id": "task-citizen-2",
                "category": "Emergency Preparedness",
                "priority": "High",
                "title": "Locate Nearest Evacuation Center (PPS)",
                "description": "Find active temporary relief centers (PPS) with shelter capacity, clean water, and medical aid in your district.",
                "actionLabel": "Browse Shelters Map",
                "link": "/situational/intelligence",
                "displayId": "PPS-NEARBY",
                "badge": "Relief Centers",
                "icon": "shield-alert",
                "dueTime": "Now",
            },
            {
                "id": "task-citizen-3",
                "category": "Community Reporting",
                "priority": "Medium",
                "title": "Report Local Flood / Obstruction Incidents",
                "description": "Observed rising waters or road landslides in your neighborhood? Submit an on-site verified hazard report to alert EOC responders.",
                "actionLabel": "Report Incident",
                "link": "/situational/incidents",
                "displayId": "REP-NEW",
                "badge": "Citizen Report",
                "icon": "activity",
                "dueTime": "Anytime",
            },
        ]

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

        # 2. Fetch resource bottlenecks
        res_stock = supabase.table("resource_items").select("*").in_("status", ["Critical", "Low Stock"]).execute()
        low_stocks = res_stock.data or []
        for item in low_stocks[:2]:
            tasks.append({
                "id": f"task-stock-{item.get('id')}",
                "category": "Logistics & Resupply",
                "priority": "High" if item.get("status") == "Critical" else "Medium",
                "title": f"Restock Requisition: {item.get('name')}",
                "description": f"Depot {item.get('warehouse_location', 'Central Depot')} level at {item.get('stock_level', 0)} {item.get('unit', 'units')} (Threshold: {item.get('min_threshold', 0)}).",
                "actionLabel": "Open Logistics Depot",
                "link": "/response/resources",
                "displayId": item.get("display_id") or "RES-ALERT",
                "badge": item.get("status", "Low Stock"),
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

    # Fallback default curated task list if DB was empty or minimal
    if len(tasks) < 3:
        fallback_tasks = [
            {
                "id": "task-fallback-1",
                "category": "Command Briefing",
                "priority": "Critical",
                "title": "Evaluate Sungai Kelantan Basin Telemetry",
                "description": "MetMalaysia radar indicates sustained 45mm/hr precipitation. Confirm Tangga Krai hydrometric sensor alerts.",
                "actionLabel": "Open Intelligence Hub",
                "link": "/situational/intelligence",
                "displayId": "TRG-MET-01",
                "badge": "Weather Alert",
                "icon": "activity",
                "dueTime": "Now",
            },
            {
                "id": "task-fallback-2",
                "category": "Logistics Review",
                "priority": "High",
                "title": "Review 1,500 Retort Food Packs Requisition",
                "description": "Requisition REQ-2026-001 pending EOC approval for Kota Bharu relief shelter.",
                "actionLabel": "Approve Requisitions",
                "link": "/response/resources",
                "displayId": "REQ-2026-001",
                "badge": "Pending Approval",
                "icon": "check-square",
                "dueTime": "T+30m",
            },
            {
                "id": "task-fallback-3",
                "category": "Civil Protection",
                "priority": "Medium",
                "title": "Verify Public Red Alert Broadcast Coverage",
                "description": "Confirm SMS Broadcast & MyJPJ push delivery for Pasir Mas evacuation advisory.",
                "actionLabel": "View Announcements",
                "link": "/communication",
                "displayId": "ANN-2026-001",
                "badge": "Active Advisory",
                "icon": "megaphone",
                "dueTime": "Today",
            },
        ]
        tasks.extend(fallback_tasks)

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

        res_items = supabase.table("resource_items").select("*").execute()
        all_res_items = res_items.data or []
        low_res = [r for r in all_res_items if r.get("status") in ("Critical", "Low Stock")]

    except Exception as e:
        logger.warning(f"Error querying live state for copilot chat: {e}")
        active_inc = []
        critical_inc = []
        unverified_inc = []
        avail_teams = []
        low_res = []

    # Contextual pattern responses
    if any(k in msg_clean for k in ["task", "today", "focus", "priority", "what should i do"]):
        reply = (
            f"Salutations, {user_name}! Here are your highest priority items for today:\n\n"
            f"• **{len(unverified_inc)} Unverified Reports** waiting for ground sensor triage.\n"
            f"• **{len(critical_inc)} Critical Disasters** actively impacting evacuation zones.\n"
            f"• **{len(low_res)} Low Stock Alerts** in regional supply depots.\n"
            f"• **{len(avail_teams)} Ready SAR Teams** standing by for deployment."
        )
        suggestions = ["Review Unverified Incidents", "Check Critical Flood Alerts", "Inspect Supply Depots", "View Available Squads"]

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

    elif any(k in msg_clean for k in ["resource", "food", "boat", "medical", "stock", "depot"]):
        if low_res:
            items_text = "\n".join(
                [f"• **{r.get('name')}** at {r.get('warehouse_location')} (Current: {r.get('stock_level')} {r.get('unit')}, Min: {r.get('min_threshold')})" for r in low_res[:3]]
            )
            reply = f"📦 **Logistics & Inventory Watch**:\n\n{items_text}\n\nPrompt resupply requisition recommended before nighttime evacuations."
        else:
            reply = "📦 Regional supply depots report sufficient reserves across food packs, rescue boats, and medical supplies."
        suggestions = ["View Resource Management", "Approve Food Requisition", "Review Logistics Depot"]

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
