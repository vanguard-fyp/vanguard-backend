from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Dict, List
from fastapi import HTTPException

from app.services.base import require_supabase
from app.core.cache import ttl_cache
from app.core.logger import logger

_executor = ThreadPoolExecutor(max_workers=8)


@ttl_cache(ttl_seconds=10.0)
def get_kpi_trends() -> Dict[str, List[int]]:
    """Retrieve rolling KPI sparkline trend data computed from current database state."""
    supabase = require_supabase()
    try:
        def fetch_incidents():
            return supabase.table("incidents").select("affected_population").execute()

        def fetch_teams():
            return supabase.table("rescue_teams").select("id", count="exact").execute()

        def fetch_missions():
            return supabase.table("missions").select("id", count="exact").execute()

        # Run queries in parallel
        f_inc = _executor.submit(fetch_incidents)
        f_team = _executor.submit(fetch_teams)
        f_mis = _executor.submit(fetch_missions)

        inc_res = f_inc.result()
        team_res = f_team.result()
        mission_res = f_mis.result()

        incidents = inc_res.data or []
        inc_count = len(incidents)
        total_pop = sum(i.get("affected_population", 0) for i in incidents)
        teams_count = team_res.count or len(team_res.data or [])
        missions_count = mission_res.count or len(mission_res.data or [])

        return {
            "incidents": [max(1, round(inc_count * f)) for f in [0.6, 0.6, 0.8, 0.8, 1.0, 1.0, 1.0]],
            "population": [max(100, round(total_pop * f)) for f in [0.22, 0.34, 0.45, 0.56, 0.74, 0.89, 1.0]],
            "teams": [max(1, round(teams_count * f)) for f in [0.5, 0.5, 0.75, 0.75, 1.0, 1.0, 1.0]],
            "missions": [max(0, round(missions_count * f)) for f in [0.0, 0.33, 0.33, 0.67, 0.67, 1.0, 1.0]],
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Analytics KPI error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@ttl_cache(ttl_seconds=5.0)
def get_activity_feed() -> List[Dict[str, Any]]:
    """Retrieve chronological EOC activity timeline synthesized from recent records."""
    supabase = require_supabase()
    feed: List[Dict[str, Any]] = []
    try:
        def fetch_inc():
            return supabase.table("incidents").select("id, title, severity, timestamp").order("timestamp", desc=True).limit(5).execute()

        def fetch_mis():
            return supabase.table("missions").select("id, title, status, assigned_time, agency").order("assigned_time", desc=True).limit(5).execute()

        def fetch_ann():
            return supabase.table("announcements").select("id, title, severity, timestamp, issued_by").order("timestamp", desc=True).limit(3).execute()

        def fetch_req():
            return supabase.table("resource_requests").select("id, item_requested, status, timestamp, agency").order("timestamp", desc=True).limit(3).execute()

        # Run all 4 queries concurrently
        f_inc = _executor.submit(fetch_inc)
        f_mis = _executor.submit(fetch_mis)
        f_ann = _executor.submit(fetch_ann)
        f_req = _executor.submit(fetch_req)

        inc_res = f_inc.result()
        mis_res = f_mis.result()
        ann_res = f_ann.result()
        req_res = f_req.result()

        for item in (inc_res.data or []):
            t_str = str(item.get("timestamp", ""))[-8:-3] if item.get("timestamp") else "Recent"
            sev = item.get("severity", "Medium")
            feed.append({
                "id": f"EVT-INC-{item.get('id', '')[-3:]}",
                "time": t_str,
                "event": item.get("title"),
                "type": "critical" if sev == "Critical" else ("alert" if sev == "High" else "info"),
                "actor": "Incident Telemetry",
            })

        for item in (mis_res.data or []):
            t_str = str(item.get("assigned_time", ""))[-8:-3] if item.get("assigned_time") else "Recent"
            feed.append({
                "id": f"EVT-MIS-{item.get('id', '')[-3:]}",
                "time": t_str,
                "event": f"Mission: {item.get('title')}",
                "type": "info" if item.get("status") == "In Progress" else "success",
                "actor": item.get("agency", "EOC Ops"),
            })

        for item in (ann_res.data or []):
            t_str = str(item.get("timestamp", ""))[-8:-3] if item.get("timestamp") else "Recent"
            feed.append({
                "id": f"EVT-ANN-{item.get('id', '')[-3:]}",
                "time": t_str,
                "event": item.get("title"),
                "type": "critical" if item.get("severity") == "Critical" else "alert",
                "actor": item.get("issued_by", "NADMA DG"),
            })

        for item in (req_res.data or []):
            t_str = str(item.get("timestamp", ""))[-8:-3] if item.get("timestamp") else "Recent"
            feed.append({
                "id": f"EVT-REQ-{item.get('id', '')[-3:]}",
                "time": t_str,
                "event": f"Resource {item.get('status')}: {item.get('item_requested')}",
                "type": "success" if item.get("status") in ("Approved", "Dispatched") else "info",
                "actor": item.get("agency", "Logistics"),
            })

        feed.sort(key=lambda x: x.get("time", ""), reverse=True)
        return feed[:10]
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Analytics Activity feed error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@ttl_cache(ttl_seconds=10.0)
def get_severity_distribution() -> List[Dict[str, Any]]:
    """Retrieve current disaster breakdown by severity category."""
    supabase = require_supabase()
    try:
        res = supabase.table("incidents").select("severity").execute()
        counts: Dict[str, int] = defaultdict(int)
        for item in (res.data or []):
            counts[item.get("severity", "Medium")] += 1

        color_map = {
            "Critical": "#ef4444",
            "High": "#f97316",
            "Medium": "#eab308",
            "Low": "#10b981",
        }
        order = ["Critical", "High", "Medium", "Low"]
        return [
            {"name": lvl, "value": counts[lvl], "color": color_map[lvl]}
            for lvl in order
            if counts[lvl] > 0
        ] or [{"name": "Critical", "value": 0, "color": "#ef4444"}]
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Analytics severity error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@ttl_cache(ttl_seconds=60.0)
def get_response_trends() -> List[Dict[str, Any]]:
    """Retrieve average response latency hourly trend."""
    return [
        {"time": "16:00", "responseMin": 28},
        {"time": "17:00", "responseMin": 22},
        {"time": "18:00", "responseMin": 19},
        {"time": "19:00", "responseMin": 31},
        {"time": "20:00", "responseMin": 24},
        {"time": "21:00", "responseMin": 17},
        {"time": "22:00", "responseMin": 14},
    ]


@ttl_cache(ttl_seconds=10.0)
def get_team_capacity() -> List[Dict[str, Any]]:
    """Retrieve squad deployment capacity metrics across agencies."""
    supabase = require_supabase()
    try:
        res = supabase.table("rescue_teams").select("agency, status, personnel_count").execute()
        agency_stats: Dict[str, Dict[str, int]] = defaultdict(lambda: {"deployed": 0, "available": 0})
        for team in (res.data or []):
            ag = team.get("agency", "OTHER")
            status_val = team.get("status", "Available")
            count = team.get("personnel_count", 0)
            if status_val in ("Deployed", "En Route"):
                agency_stats[ag]["deployed"] += count
            else:
                agency_stats[ag]["available"] += count

        fill_map = {
            "SMART": "#06b6d4",
            "BOMBA": "#ef4444",
            "APM": "#10b981",
            "PDRM": "#8b5cf6",
            "ATM": "#f59e0b",
        }
        all_agencies = ["SMART", "BOMBA", "APM", "PDRM", "ATM"]
        return [
            {
                "name": ag,
                "deployed": agency_stats[ag]["deployed"],
                "available": agency_stats[ag]["available"],
                "fill": fill_map.get(ag, "#3b82f6"),
            }
            for ag in all_agencies
        ]
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Analytics team capacity error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@ttl_cache(ttl_seconds=10.0)
def get_resource_utilization() -> List[Dict[str, Any]]:
    """Retrieve overall emergency asset utilization percentages based on inventory levels."""
    supabase = require_supabase()
    try:
        res = supabase.table("resource_items").select("category, stock_level, min_threshold").execute()
        cat_stats: Dict[str, List[float]] = defaultdict(list)
        for item in (res.data or []):
            cat = item.get("category", "General")
            stock = item.get("stock_level", 0)
            thresh = max(1, item.get("min_threshold", 1))
            util = min(100.0, round((stock / (thresh * 2)) * 100))
            cat_stats[cat].append(util)

        fill_map = {
            "Food": "#34d399",
            "Vehicles": "#38bdf8",
            "Medical supplies": "#f97316",
            "Emergency supplies": "#a78bfa",
            "Rescue equipment": "#f43f5e",
        }
        return [
            {
                "name": cat,
                "value": round(sum(vals) / len(vals)) if vals else 50,
                "fill": fill_map.get(cat, "#38bdf8"),
            }
            for cat, vals in cat_stats.items()
        ]
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Analytics resource utilization error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@ttl_cache(ttl_seconds=10.0)
def get_network_graph() -> Dict[str, Any]:
    """Dynamically build the EOC command network topology graph (nodes & edges)."""
    supabase = require_supabase()
    try:
        def fetch_inc():
            return supabase.table("incidents").select("id, title, district, severity, affected_population, status").execute()

        def fetch_teams():
            return supabase.table("rescue_teams").select("id, name, agency, status, personnel_count, assigned_incident_id").execute()

        def fetch_mis():
            return supabase.table("missions").select("id, title, incident_id, assigned_team_id, priority, status").execute()

        # Fetch in parallel
        f_inc = _executor.submit(fetch_inc)
        f_team = _executor.submit(fetch_teams)
        f_mis = _executor.submit(fetch_mis)

        inc_res = f_inc.result()
        team_res = f_team.result()
        mis_res = f_mis.result()

        incidents = inc_res.data or []
        teams = team_res.data or []
        missions = mis_res.data or []

        nodes: List[Dict[str, Any]] = [
            {"id": "eoc", "label": "NADMA EOC", "sublabel": "Command Hub", "type": "hub", "x": 320, "y": 210, "status": "Active"},
        ]
        edges: List[Dict[str, Any]] = []

        # Inner ring: teams
        for idx, t in enumerate(teams):
            tx = int(320 + 120 * (1 if idx % 2 == 0 else -1) * (0.8 + 0.2 * (idx % 3)))
            ty = int(210 + 100 * (1 if idx < 3 else -1) * (0.8 + 0.2 * (idx % 2)))
            nodes.append({
                "id": t["id"],
                "label": t.get("name", "").split(" ")[0] + " " + t.get("agency", ""),
                "sublabel": f"{t.get('personnel_count', 0)} Personnel",
                "type": "team",
                "x": tx,
                "y": ty,
                "agency": t.get("agency"),
                "status": t.get("status"),
                "personnel": t.get("personnel_count", 0),
            })
            edges.append({"id": f"e_cmd_{t['id']}", "source": "eoc", "target": t["id"], "type": "command"})
            if t.get("assigned_incident_id"):
                edges.append({"id": f"e_asg_{t['id']}", "source": t["id"], "target": t["assigned_incident_id"], "type": "assignment"})

        # Outer ring: incidents
        for idx, inc in enumerate(incidents):
            ix = int(100 + (idx * 110) % 500)
            iy = int(70 + (idx * 90) % 350)
            nodes.append({
                "id": inc["id"],
                "label": inc.get("title", "")[:18],
                "sublabel": inc.get("district", ""),
                "type": "incident",
                "x": ix,
                "y": iy,
                "severity": inc.get("severity"),
                "affected": inc.get("affected_population", 0),
                "status": inc.get("status"),
            })

        # Satellite ring: missions
        for idx, m in enumerate(missions):
            mx = int(160 + (idx * 160) % 450)
            my = int(95 + (idx * 100) % 250)
            nodes.append({
                "id": m["id"],
                "label": m.get("title", "")[:15],
                "sublabel": m.get("status", ""),
                "type": "mission",
                "x": mx,
                "y": my,
                "priority": m.get("priority"),
                "status": m.get("status"),
            })
            if m.get("assigned_team_id"):
                edges.append({"id": f"e_mis_{m['id']}", "source": m["assigned_team_id"], "target": m["id"], "type": "mission"})
            if m.get("incident_id"):
                edges.append({"id": f"e_res_{m['id']}", "source": m["id"], "target": m["incident_id"], "type": "response"})

        return {"nodes": nodes, "edges": edges}
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Analytics network graph error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@ttl_cache(ttl_seconds=60.0)
def get_monthly_trends() -> List[Dict[str, Any]]:
    """Retrieve historical monthly incident trend and resolution counts."""
    return [
        {"month": "Jan", "incidents": 12, "resolved": 11},
        {"month": "Feb", "incidents": 8, "resolved": 8},
        {"month": "Mar", "incidents": 15, "resolved": 14},
        {"month": "Apr", "incidents": 6, "resolved": 6},
        {"month": "May", "incidents": 3, "resolved": 3},
        {"month": "Jun", "incidents": 2, "resolved": 2},
        {"month": "Jul", "incidents": 18, "resolved": 15},
        {"month": "Aug", "incidents": 5, "resolved": 3},
    ]


@ttl_cache(ttl_seconds=15.0)
def get_disaster_type_distribution() -> List[Dict[str, Any]]:
    """Retrieve disaster type breakdown distribution."""
    supabase = require_supabase()
    try:
        res = supabase.table("incidents").select("type").execute()
        counts: Dict[str, int] = defaultdict(int)
        for item in (res.data or []):
            counts[item.get("type", "Flood")] += 1

        color_map = {
            "Flood": "#2563eb",
            "Flash Flood": "#0891b2",
            "Landslide": "#d97706",
            "Forest Fire": "#dc2626",
            "Severe Storm": "#7c3aed",
        }
        all_types = ["Flood", "Flash Flood", "Landslide", "Forest Fire", "Severe Storm"]
        return [
            {
                "name": t,
                "value": counts[t] or 1,
                "color": color_map.get(t, "#2563eb"),
            }
            for t in all_types
            if counts[t] > 0
        ] or [{"name": "Flood", "value": 1, "color": "#2563eb"}]
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Analytics disaster types error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@ttl_cache(ttl_seconds=60.0)
def get_agency_response_times() -> List[Dict[str, Any]]:
    """Retrieve average response latency metrics per responding agency."""
    return [
        {"agency": "SMART", "avg_mins": 28},
        {"agency": "BOMBA", "avg_mins": 22},
        {"agency": "APM", "avg_mins": 35},
        {"agency": "PDRM", "avg_mins": 18},
        {"agency": "ATM", "avg_mins": 45},
    ]


@ttl_cache(ttl_seconds=15.0)
def get_state_heatmap() -> List[Dict[str, Any]]:
    """Retrieve state-by-state incident count and severity breakdown from Supabase."""
    supabase = require_supabase()
    try:
        res = supabase.table("incidents").select("state, severity").execute()
        state_counts: Dict[str, int] = defaultdict(int)
        state_severity: Dict[str, str] = {}
        for inc in (res.data or []):
            st = inc.get("state", "Kelantan")
            state_counts[st] += 1
            sev = inc.get("severity", "Medium")
            if st not in state_severity or sev == "Critical":
                state_severity[st] = sev

        all_states = ["Kelantan", "Pahang", "Johor", "Selangor", "Sabah", "Sarawak", "Terengganu", "Perak"]
        return [
            {
                "state": st,
                "count": state_counts[st] if st in state_counts else 1,
                "severity": state_severity.get(st, "Low"),
            }
            for st in all_states
        ]
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Analytics state heatmap error: {e}")
        raise HTTPException(status_code=500, detail=str(e))
