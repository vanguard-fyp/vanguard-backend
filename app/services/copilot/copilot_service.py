import threading
import time
from typing import Any, Callable, Dict, List, Optional

from app.core.logger import logger
from app.services.base import require_supabase, run_parallel

# The list is the same for every officer role, so one shared entry is kept.
_CACHE_KEY = "all"
_TASKS_CACHE: Dict[str, tuple[float, List[Dict[str, Any]]]] = {}
TASKS_CACHE_TTL_SECONDS = 45.0
# Past the TTL a cached list is still returned at once (and refreshed in the
# background) for this long, so opening the dashboard never waits on a rebuild.
TASKS_STALE_OK_SECONDS = 600.0

_refreshing: set[str] = set()
_refresh_lock = threading.Lock()


def get_today_focus_tasks(current_user: Optional[Dict[str, Any]] = None, force_refresh: bool = False) -> List[Dict[str, Any]]:
    """
    Generate dynamic, intelligent 'Today's Priority Task List' for the logged-in officer/admin
    by analyzing real-time incidents, sensor breaches, resource deficits, and SAR missions.

    Results are cached in-memory for 45 seconds; an older list (up to 10 minutes)
    is returned immediately while a fresh one is built in the background.
    """
    user_role = _CACHE_KEY

    hit = _TASKS_CACHE.get(user_role)
    if not force_refresh and hit:
        age = time.time() - hit[0]
        if age < TASKS_CACHE_TTL_SECONDS:
            return [dict(t) for t in hit[1]]
        if age < TASKS_STALE_OK_SECONDS:
            _refresh_in_background(user_role)
            return [dict(t) for t in hit[1]]

    return [dict(t) for t in _refresh(user_role)]


def warm_cache() -> None:
    """Build the list once at startup so the first briefing opens instantly."""
    try:
        _refresh(_CACHE_KEY)
    except Exception as e:  # noqa: BLE001
        logger.warning(f"copilot tasks: warm-up failed: {e}")


def _refresh(user_role: str) -> List[Dict[str, Any]]:
    tasks = _compute_tasks()
    _TASKS_CACHE[user_role] = (time.time(), tasks)
    return tasks


def _refresh_in_background(user_role: str) -> None:
    with _refresh_lock:
        if user_role in _refreshing:
            return
        _refreshing.add(user_role)

    def run() -> None:
        try:
            _refresh(user_role)
        except Exception as e:  # noqa: BLE001
            logger.warning(f"copilot tasks: background refresh failed: {e}")
        finally:
            with _refresh_lock:
                _refreshing.discard(user_role)

    threading.Thread(target=run, name="copilot-tasks-refresh", daemon=True).start()


def _safe(label: str, fn: Callable[[], Any], default: Any) -> Callable[[], Any]:
    """Wrap one source so a failure only drops its tasks."""
    def run() -> Any:
        try:
            return fn()
        except Exception as e:  # noqa: BLE001
            logger.warning(f"copilot tasks: {label} unavailable: {e}")
            return default
    return run


def _compute_tasks() -> List[Dict[str, Any]]:
    """Fetch every source at the same time (each is an independent round trip
    to the hosted database), then build the prioritised list."""
    supabase = require_supabase()

    def incidents() -> List[Dict[str, Any]]:
        return (
            supabase.table("incidents")
            .select("id, display_id, title, status, severity, district, state, affected_population")
            .neq("status", "Resolved")
            .neq("status", "Rejected")
            .execute()
        ).data or []

    def requests() -> List[Dict[str, Any]]:
        return (
            supabase.table("resource_requests")
            .select("*, resource_types(name, unit), warehouses(name)")
            .eq("status", "Pending Approval")
            .order("requested_at", desc=True)
            .limit(2)
            .execute()
        ).data or []

    def low_stock() -> List[Dict[str, Any]]:
        return (
            supabase.table("warehouse_inventory")
            .select("*, resource_types(name, unit, display_id), warehouses(name)")
            .in_("status", ["Critical", "Low Stock"])
            .limit(2)
            .execute()
        ).data or []

    def missions() -> List[Dict[str, Any]]:
        return (
            supabase.table("missions")
            .select("id, display_id, title, status, objective")
            .eq("status", "In Progress")
            .execute()
        ).data or []

    def predictions() -> List[Dict[str, Any]]:
        from app.services.intelligence.prediction_service import TABLE

        return (
            supabase.table(TABLE)
            .select("id, prediction_key, hazard_type, district, state, hazard_score, projected_within_hours")
            .eq("is_current", True).eq("status", "active")
            .order("hazard_score", desc=True).order("generated_at", desc=True)
            .limit(2)
            .execute()
        ).data or []

    def wider_events() -> List[Dict[str, Any]]:
        from app.services.intelligence.events import list_events

        # Only the spread / under-declared check is needed here, not the
        # combined risk score (the slow part).
        return list_events(score=False)

    def false_alarms() -> List[Dict[str, Any]]:
        from app.services.intelligence import repository as repo

        active = (
            supabase.table("incidents").select("id, display_id, title")
            .neq("status", "Resolved").neq("status", "Rejected").neq("status", "Archived").execute()
        ).data or []
        latest = repo.latest_usable_for_incidents(supabase, [str(i["id"]) for i in active])
        return [i for i in active if ((latest.get(str(i["id"])) or {}).get("credibility") or {}).get("verdict") == "Possibly false"]

    from app.services.intelligence import relief_centres

    (incident_rows, pending_requests, stock, active_missions,
     current_predictions, events, flagged, open_centres) = run_parallel(
        _safe("incidents", incidents, None),
        _safe("resource requests", requests, []),
        _safe("inventory", low_stock, []),
        _safe("missions", missions, []),
        _safe("predictions", predictions, []),
        _safe("wider events", wider_events, []),
        _safe("evidence checks", false_alarms, []),
        _safe("JKM relief centres", relief_centres.centres_nowait, None),
    )
    active_incidents: List[Dict[str, Any]] = incident_rows or []

    tasks: List[Dict[str, Any]] = []

    # 1. Incidents: unverified reports, then critical active ones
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

    critical_active = [i for i in active_incidents if i.get("severity") == "Critical" and i.get("status") != "Unverified"]
    for inc in critical_active[:2]:
        display_id = inc.get("display_id") or inc.get("id", "")[:8].upper()
        tasks.append({
            "id": f"task-contain-{inc.get('id')}",
            "category": "Emergency Containment",
            "priority": "Critical",
            "title": f"Level 3 Command: {inc.get('title')}",
            "description": f"Affected population: ~{inc.get('affected_population') or 0:,} people in {inc.get('district', '')}. Ensure multi-agency barrier & evacuation corridors.",
            "actionLabel": "Track in Intelligence",
            "link": "/situational/intelligence",
            "displayId": display_id,
            "badge": "Critical Inundation",
            "icon": "shield-alert",
            "dueTime": "Today",
        })

    # 2. Pending resource requests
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
            "description": f"{agency} requested {qty} {unit} for {district} ({wh_name}). Urgency: {urgency}. Justification: {(req.get('justification') or 'Urgent relief deployment')[:80]}",
            "actionLabel": "Review & Dispatch",
            "link": "/response/resources",
            "displayId": display_id,
            "badge": f"{urgency} Urgency",
            "icon": "package",
            "dueTime": "Immediate Review" if urgency == "Critical" else "Within 2 Hours",
        })

    # If fewer than 2 requests, supplement with low/critical warehouse inventory items
    for inv in stock[: max(0, 2 - len(pending_requests))]:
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

    # 3. Active rescue missions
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

    # 4. Intelligence: early warnings, under-declared wider events, possible false alarms
    tasks.extend(_intelligence_tasks(current_predictions, events, flagged))

    # 5. People already in JKM relief centres where no incident is recorded here
    # (only when both lists were read: a failed read must not look like a gap).
    if incident_rows is not None and open_centres:
        tasks.extend(_relief_gap_tasks(relief_centres.uncovered_districts(open_centres, incident_rows)))

    # Sort tasks: Critical first, then High, then Medium
    priority_weight = {"Critical": 0, "High": 1, "Medium": 2, "Low": 3}
    tasks.sort(key=lambda t: priority_weight.get(t.get("priority", "Medium"), 4))
    return tasks[:8]


def _score_priority(score: Any) -> str:
    s = float(score or 0)
    return "Critical" if s >= 80 else ("High" if s >= 65 else "Medium")


def _relief_gap_tasks(gaps: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """JKM has people evacuated in a district with no active incident: an officer decides."""
    return [{
        "id": f"task-jkm-gap-{g['state']}-{g['district']}",
        "category": "Relief Centres",
        "priority": "High",
        "title": f"No incident recorded: {g['district']}, {g['state']}",
        "description": (
            f"JKM reports {g['open']} relief centre{'' if g['open'] == 1 else 's'} open with {g['victims']} victims "
            "here, but Vanguard has no active incident. Confirm and create one if needed."
        ),
        "actionLabel": "Open Incidents",
        "link": "/situational/incidents",
        "displayId": f"{g['open']} PPS open",
        "badge": "JKM",
        "icon": "alert-triangle",
        "dueTime": "Today",
    } for g in gaps[:2]]


def _intelligence_tasks(
    predictions: List[Dict[str, Any]],
    events: List[Dict[str, Any]],
    flagged: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """Early warnings, under-declared wider events and possible false alarms (each source optional)."""
    tasks: List[Dict[str, Any]] = []
    for p in sorted(predictions, key=lambda r: -(r.get("hazard_score") or 0))[:2]:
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

    for ev in [e for e in events if e.get("under_declared")][:1]:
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
    return tasks
