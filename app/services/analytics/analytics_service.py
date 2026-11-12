from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import re
from typing import Any, Dict, List, Optional, Tuple, cast
from fastapi import HTTPException


from app.services.base import require_supabase
from app.core.cache import ttl_cache
from app.core.logger import logger

_executor = ThreadPoolExecutor(max_workers=8)
# Outer tasks (a whole year's stats) that themselves submit to _executor.
_outer = ThreadPoolExecutor(max_workers=4)


@ttl_cache(ttl_seconds=10.0)
def get_kpi_trends() -> Dict[str, Any]:
    """Sparkline series for the dashboard KPI cards.

    * incidents  — NEW incidents per bucket, by ``occurred_at``
    * population — CUMULATIVE reported affected population at each bucket end:
      latest ``incident_impact_snapshots`` figure per incident that had occurred
      by then (figures marked unknown are excluded)
    * missions   — missions by ``created_at``

    Window: the 7 most recent days (Asia/Kuala_Lumpur). When nothing happened in
    that window, it ends at the latest record instead. When all records in the
    window fall within 24 hours, hourly buckets (12 h) are used, otherwise daily
    buckets (7 days) — so a burst of reports on one day is not drawn as a single
    bar. ``bucket``, ``labels`` and ``window_end`` say exactly what is shown.
    Nothing is padded or synthesised.
    """
    from datetime import timedelta

    supabase = require_supabase()
    try:
        f_inc = _executor.submit(
            lambda: supabase.table("incidents").select("id, occurred_at, affected_population, field_verification").execute()
        )
        f_mis = _executor.submit(lambda: supabase.table("missions").select("created_at").execute())
        inc_rows = cast(List[Dict[str, Any]], f_inc.result().data or [])
        mis_rows = cast(List[Dict[str, Any]], f_mis.result().data or [])

        myt = timezone(timedelta(hours=8))
        now = datetime.now(myt)

        def _local(ts: Any) -> Optional[datetime]:
            dt = _parse_iso_datetime(ts)
            return dt.astimezone(myt) if dt else None

        incidents = [(t, r) for r in inc_rows if (t := _local(r.get("occurred_at"))) and t <= now]
        missions = [t for r in mis_rows if (t := _local(r.get("created_at"))) and t <= now]
        times = [t for t, _ in incidents] + missions

        end = now
        if times and not any(t >= now - timedelta(days=7) for t in times):
            end = max(times)
        recent = [t for t in times if end - timedelta(days=7) < t <= end]
        hourly = bool(recent) and (max(recent) - min(recent)) <= timedelta(hours=24)

        if hourly:
            end_bucket = end.replace(minute=0, second=0, microsecond=0)
            starts = [end_bucket - timedelta(hours=i) for i in range(11, -1, -1)]
            step = timedelta(hours=1)
            labels = [b.strftime("%d %b %H:00") for b in starts]
        else:
            end_day = end.replace(hour=0, minute=0, second=0, microsecond=0)
            starts = [end_day - timedelta(days=i) for i in range(6, -1, -1)]
            step = timedelta(days=1)
            labels = [b.strftime("%d %b") for b in starts]

        def _bucket(t: datetime) -> Optional[int]:
            for i, b in enumerate(starts):
                if b <= t < b + step:
                    return i
            return None

        inc_series = [0] * len(starts)
        mis_series = [0] * len(starts)
        for t, _ in incidents:
            i = _bucket(t)
            if i is not None:
                inc_series[i] += 1

        # Population: cumulative reported affected at each bucket end — for every
        # incident that had occurred by then, its latest impact snapshot recorded
        # by then (the incident's current figure when no snapshot was recorded yet).
        known = [
            (t, r) for t, r in incidents
            if not (isinstance(fv := r.get("field_verification") or {}, dict) and fv.get("affected_population") == "unknown")
        ]
        history: Dict[str, List[Tuple[datetime, int]]] = defaultdict(list)
        ids = [str(r["id"]) for _, r in known if r.get("id")]
        if ids:
            snaps = cast(
                List[Dict[str, Any]],
                supabase.table("incident_impact_snapshots").select("incident_id, affected_population, recorded_at")
                .in_("incident_id", ids).execute().data or []
            )
            for s in snaps:
                st = _local(s.get("recorded_at"))
                if st is not None and s.get("affected_population") is not None:
                    history[str(s.get("incident_id"))].append((st, int(s["affected_population"])))
            for h in history.values():
                h.sort(key=lambda x: x[0])

        pop_series: List[int] = []
        for b in starts:
            bucket_end = b + step
            total = 0
            for t, r in known:
                if t >= bucket_end:
                    continue
                recorded = [v for st, v in history.get(str(r.get("id")), []) if st < bucket_end]
                total += recorded[-1] if recorded else int(r.get("affected_population") or 0)
            pop_series.append(total)
        for t in missions:
            i = _bucket(t)
            if i is not None:
                mis_series[i] += 1

        return {
            "bucket": "hour" if hourly else "day",
            "labels": labels,
            "days": [b.date().isoformat() for b in starts],
            "window_end": end.isoformat(),
            "is_current_window": end == now,
            "incidents": inc_series,
            "population": pop_series,
            "missions": mis_series,
            "teams": [],
            "basis": "incidents/missions: new per bucket; population: cumulative reported affected at bucket end",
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
        def fetch_inc() -> Any:
            return supabase.table("incidents").select("id, title, severity, occurred_at, status").neq("status", "Resolved").neq("status", "Rejected").order("occurred_at", desc=True).limit(5).execute()

        def fetch_mis() -> Any:
            return supabase.table("missions").select(
                "id, title, status, created_at, "
                "mission_assignments(assigned_at, rescue_teams(agency))"
            ).neq("status", "Completed").neq("status", "Aborted").order("created_at", desc=True).limit(5).execute()

        def fetch_ann() -> Any:
            return supabase.table("announcements").select("id, title, severity, issued_at").order("issued_at", desc=True).limit(3).execute()

        def fetch_req() -> Any:
            return supabase.table("resource_requests").select(
                "id, status, requested_at, agency, resource_types(name)"
            ).order("requested_at", desc=True).limit(3).execute()

        # Run all 4 queries concurrently
        f_inc = _executor.submit(fetch_inc)
        f_mis = _executor.submit(fetch_mis)
        f_ann = _executor.submit(fetch_ann)
        f_req = _executor.submit(fetch_req)

        inc_res = f_inc.result()
        mis_res = f_mis.result()
        ann_res = f_ann.result()
        req_res = f_req.result()

        inc_rows = cast(List[Dict[str, Any]], inc_res.data or [])
        mis_rows = cast(List[Dict[str, Any]], mis_res.data or [])
        ann_rows = cast(List[Dict[str, Any]], ann_res.data or [])
        req_rows = cast(List[Dict[str, Any]], req_res.data or [])

        for item in inc_rows:
            ts_raw = item.get("occurred_at", "")
            sev = item.get("severity", "Medium")
            feed.append({
                "id": f"EVT-INC-{item.get('id', '')[-6:]}",
                "time": ts_raw or "",
                "event": item.get("title"),
                "type": "critical" if sev == "Critical" else ("alert" if sev == "High" else "info"),
                "actor": "Incident Telemetry",
            })

        for item in mis_rows:
            # assigned_at lives in mission_assignments; fall back to mission created_at
            asgn_list = item.get("mission_assignments") or []
            first_asgn = asgn_list[0] if isinstance(asgn_list, list) and asgn_list else None
            ts_raw = (first_asgn.get("assigned_at") if isinstance(first_asgn, dict) else None) or item.get("created_at", "")
            # agency lives in the joined rescue_teams inside mission_assignments
            team = (first_asgn.get("rescue_teams") or {}) if isinstance(first_asgn, dict) else None
            agency_val = (team.get("agency") if isinstance(team, dict) else None) or "EOC Ops"
            feed.append({
                "id": f"EVT-MIS-{item.get('id', '')[-6:]}",
                "time": ts_raw or "",
                "event": f"Mission: {item.get('title')}",
                "type": "info" if item.get("status") == "In Progress" else "success",
                "actor": agency_val,
            })

        for item in ann_rows:
            ts_raw = item.get("issued_at", "")
            feed.append({
                "id": f"EVT-ANN-{item.get('id', '')[-6:]}",
                "time": ts_raw or "",
                "event": item.get("title"),
                "type": "critical" if item.get("severity") == "Critical" else "alert",
                "actor": "NADMA DG",
            })

        for item in req_rows:
            ts_raw = item.get("requested_at", "")
            rt = item.get("resource_types") or {}
            item_name = (rt.get("name") if isinstance(rt, dict) else None) or "Resource"
            feed.append({
                "id": f"EVT-REQ-{item.get('id', '')[-6:]}",
                "time": ts_raw or "",
                "event": f"Resource {item.get('status')}: {item_name}",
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
        res = supabase.table("incidents").select("severity").neq("status", "Resolved").neq("status", "Rejected").execute()
        counts: Dict[str, int] = defaultdict(int)
        for item in cast(List[Dict[str, Any]], res.data or []):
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


@ttl_cache(ttl_seconds=30.0)
def get_response_trends() -> List[Dict[str, Any]]:
    """Dispatch latency (incident occurred -> first team assigned), averaged per
    hour-of-day of the incident (Asia/Kuala_Lumpur). Only hours with
    measurements are returned; ``samples`` says how many back each point."""
    from datetime import timedelta

    try:
        myt = timezone(timedelta(hours=8))
        by_hour: Dict[str, List[float]] = defaultdict(list)
        for d in _dispatch_latencies():
            by_hour[f"{d['occurred_at'].astimezone(myt).hour:02d}:00"].append(d["minutes"])
        return [
            {"time": h, "response_min": round(sum(v) / len(v)), "samples": len(v)}
            for h, v in sorted(by_hour.items())
        ]
    except Exception as e:
        logger.error(f"Analytics response trends error: {e}")
        raise HTTPException(status_code=503, detail="Operational data is temporarily unavailable")


@ttl_cache(ttl_seconds=10.0)
def get_team_capacity() -> List[Dict[str, Any]]:
    """Personnel capacity per agency using the SAME rule as Rescue Operations.

    deployed  = personnel committed to active assignments (capacity_service)
    available = eligible teams' uncommitted personnel
    unavailable = personnel of Off-Duty teams (inactive teams are excluded)
    """
    from app.services.mission.capacity_service import aggregate_by_agency, load_capacity_snapshot

    supabase = require_supabase()
    try:
        teams, capacity = load_capacity_snapshot(supabase)
        by_agency = aggregate_by_agency(teams, capacity)
        fill_map = {
            "SMART": "#06b6d4",
            "BOMBA": "#ef4444",
            "APM": "#10b981",
            "PDRM": "#8b5cf6",
            "ATM": "#f59e0b",
        }
        all_agencies = ["SMART", "BOMBA", "APM", "PDRM", "ATM"]
        empty = {"total": 0, "deployed": 0, "available": 0, "unavailable": 0}
        return [
            {
                "name": ag,
                "total": by_agency.get(ag, empty)["total"],
                "deployed": by_agency.get(ag, empty)["deployed"],
                "available": by_agency.get(ag, empty)["available"],
                "unavailable": by_agency.get(ag, empty)["unavailable"],
                "fill": fill_map.get(ag, "#3b82f6"),
            }
            for ag in all_agencies
        ]
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Analytics team capacity error: {e}")
        raise HTTPException(status_code=500, detail="Could not compute team capacity")


@ttl_cache(ttl_seconds=10.0)
def get_resource_utilization() -> List[Dict[str, Any]]:
    """Share of stock committed to approved requisitions, per resource category.

    allocated = quantity of requests in Approved / Dispatched / Delivered
    (pending requests are NOT allocations; replenishment orders add stock and
    are excluded). value = allocated / (allocated + stock on hand) x 100.
    Categories with neither stock nor allocations are omitted.
    """
    supabase = require_supabase()
    try:
        f_it = _executor.submit(
            lambda: supabase.table("warehouse_inventory").select("stock_level, resource_types(category)").execute()
        )
        f_req = _executor.submit(
            lambda: supabase.table("resource_requests")
            .select("quantity_requested, status, justification, resource_types(category)")
            .execute()
        )
        items = cast(List[Dict[str, Any]], f_it.result().data or [])
        reqs = cast(List[Dict[str, Any]], f_req.result().data or [])

        def _cat(row: Dict[str, Any]) -> str:
            rt = row.get("resource_types") or {}
            return (rt.get("category") if isinstance(rt, dict) else None) or "Uncategorised"

        stock: Dict[str, int] = defaultdict(int)
        for it in items:
            stock[_cat(it)] += int(it.get("stock_level") or 0)
        allocated: Dict[str, int] = defaultdict(int)
        for r in reqs:
            if r.get("status") not in ("Approved", "Dispatched", "Delivered"):
                continue
            if "REPLENISHMENT" in str(r.get("justification") or "").upper() or r.get("request_type") == "replenishment":
                continue
            allocated[_cat(r)] += int(r.get("quantity_requested") or 0)

        fill_map = {
            "Food": "#34d399",
            "Vehicles": "#38bdf8",
            "Medical supplies": "#f97316",
            "Emergency supplies": "#a78bfa",
            "Rescue equipment": "#f43f5e",
        }
        results: List[Dict[str, Any]] = []
        for cat in sorted(set(stock) | set(allocated)):
            total = stock[cat] + allocated[cat]
            if total <= 0:
                continue
            results.append({
                "name": cat,
                "value": round(allocated[cat] / total * 100),
                "allocated": allocated[cat],
                "stock": stock[cat],
                "fill": fill_map.get(cat, "#38bdf8"),
            })
        return results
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
        def fetch_inc() -> Any:
            return supabase.table("incidents").select("id, title, district, severity, affected_population, status").neq("status", "Resolved").neq("status", "Rejected").execute()

        def fetch_teams() -> Any:
            return supabase.table("rescue_teams").select("id, name, agency, status, personnel_count").execute()

        def fetch_mis() -> Any:
            return supabase.table("missions").select(
                "id, title, incident_id, priority, status, "
                "mission_assignments(team_id)"
            ).neq("status", "Completed").neq("status", "Aborted").execute()

        f_inc = _executor.submit(fetch_inc)
        f_team = _executor.submit(fetch_teams)
        f_mis = _executor.submit(fetch_mis)

        inc_res = f_inc.result()
        team_res = f_team.result()
        mis_res = f_mis.result()

        incidents = cast(List[Dict[str, Any]], inc_res.data or [])
        teams = cast(List[Dict[str, Any]], team_res.data or [])
        missions = cast(List[Dict[str, Any]], mis_res.data or [])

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
            # Team→incident edges are now derived from mission_assignments (see mission loop below)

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
            if m.get("incident_id"):
                edges.append({"id": f"e_res_{m['id']}", "source": m["id"], "target": m["incident_id"], "type": "response"})
            for asgn in (m.get("mission_assignments") or []):
                team_id = asgn.get("team_id") if isinstance(asgn, dict) else None
                if team_id:
                    edges.append({"id": f"e_mis_{m['id']}_{team_id}", "source": team_id, "target": m["id"], "type": "mission"})

        return {"nodes": nodes, "edges": edges}
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Analytics network graph error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


def _parse_iso_datetime(ts_str: Optional[str]) -> Optional[datetime]:
    """Safely parse ISO and PostgreSQL timestamptz strings into datetime objects."""
    if not ts_str:
        return None
    s = str(ts_str).strip().replace("Z", "+00:00")
    s = re.sub(r'([+-]\d{2})$', r'\1:00', s)
    try:
        return datetime.fromisoformat(s)
    except (ValueError, TypeError):
        return None


ALL_MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
_MYT_OFFSET_HOURS = 8


def _myt(dt: datetime) -> datetime:
    from datetime import timedelta

    return dt.astimezone(timezone(timedelta(hours=_MYT_OFFSET_HOURS)))


# ─── Reporting periods ────────────────────────────────────────────────────────
# Every ``year`` parameter in this module is a period key: a calendar year
# ("2026") or a Northeast Monsoon season ("NEM2025" = 1 Nov 2025 to 31 Mar 2026,
# the fixed window used to compare seasons; MET's declared start and end dates
# vary by a few days each year). Times are compared in Malaysia time.
SEASON_PREFIX = "NEM"
SEASON_MONTHS = ["Nov", "Dec", "Jan", "Feb", "Mar"]


def _season_start_year(period: str) -> Optional[int]:
    p = str(period).strip().upper()
    if p.startswith(SEASON_PREFIX) and p[len(SEASON_PREFIX):].isdigit():
        return int(p[len(SEASON_PREFIX):])
    return None


def _validate_period(period: str) -> None:
    if _season_start_year(period) is None and not str(period).strip().isdigit():
        raise HTTPException(status_code=422, detail=f"Unknown period '{period}'. Use a year (2026) or a season (NEM2025).")


def _in_period(dt_myt: datetime, period: str) -> bool:
    start = _season_start_year(period)
    if start is None:
        return str(dt_myt.year) == str(period).strip()
    return (dt_myt.year == start and dt_myt.month >= 11) or (dt_myt.year == start + 1 and dt_myt.month <= 3)


def prior_period(period: str) -> str:
    """The period before: the previous year, or the previous monsoon season."""
    _validate_period(period)
    start = _season_start_year(period)
    return f"{SEASON_PREFIX}{start - 1}" if start is not None else str(int(period) - 1)


def period_label(period: str) -> str:
    """Human label: "2026" or "NEM 2025/26 (Nov 2025 – Mar 2026)"."""
    start = _season_start_year(period)
    if start is None:
        return str(period)
    return f"NEM {start}/{str(start + 1)[-2:]} (Nov {start} – Mar {start + 1})"


def period_short_label(period: str) -> str:
    start = _season_start_year(period)
    return str(period) if start is None else f"NEM {start}/{str(start + 1)[-2:]}"


def _year_incidents(supabase: Any, year: str, columns: str) -> List[Dict[str, Any]]:
    """Incidents whose occurred_at falls in the period ``year`` (Malaysia time); _dt attached."""
    _validate_period(year)
    rows = cast(List[Dict[str, Any]], supabase.table("incidents").select(columns).execute().data or [])
    out: List[Dict[str, Any]] = []
    for r in rows:
        dt = _parse_iso_datetime(r.get("occurred_at"))
        if dt and _in_period(_myt(dt), year):
            out.append({**r, "_dt": _myt(dt)})
    return out


def _months_for(year: str) -> List[str]:
    """The period's months, cut at the current month while the period is in progress."""
    now = _myt(datetime.now(timezone.utc))
    start = _season_start_year(year)
    if start is None:
        if str(year) == str(now.year):
            return ALL_MONTHS[: now.month]
        return list(ALL_MONTHS)
    months: List[str] = []
    for i, m in enumerate(SEASON_MONTHS):
        y, mo = (start, 11 + i) if i < 2 else (start + 1, i - 1)
        if (y, mo) > (now.year, now.month):
            break
        months.append(m)
    return months


def _reported_affected(r: Dict[str, Any]) -> int:
    fv = r.get("field_verification") or {}
    if isinstance(fv, dict) and fv.get("affected_population") == "unknown":
        return 0
    return int(r.get("affected_population") or 0)


@ttl_cache(ttl_seconds=30.0)
def get_monthly_trends(year: str = "2026") -> List[Dict[str, Any]]:
    """Incidents reported per month (by occurred_at) and how many of those are now resolved."""
    supabase = require_supabase()
    months = _months_for(year)
    monthly = {m: {"incidents": 0, "resolved": 0} for m in months}
    for r in _year_incidents(supabase, year, "occurred_at, status"):
        m = ALL_MONTHS[r["_dt"].month - 1]
        if m not in monthly:
            continue
        monthly[m]["incidents"] += 1
        if r.get("status") in ("Resolved", "Closed"):
            monthly[m]["resolved"] += 1
    return [{"month": m, **monthly[m]} for m in months]


DISASTER_TYPE_COLORS = {
    "Flood": "#2563eb",
    "Flash Flood": "#0891b2",
    "Landslide": "#d97706",
    "Forest Fire": "#dc2626",
    "Severe Storm": "#7c3aed",
    "Haze": "#64748b",
    "Earthquake": "#be123c",
    "Drought": "#ca8a04",
    "Other": "#94a3b8",
}


@ttl_cache(ttl_seconds=15.0)
def get_disaster_type_distribution(year: Optional[str] = None) -> List[Dict[str, Any]]:
    """Incident count and share per disaster type, for every type in disaster_types.

    Types with no incidents are included with 0 so the breakdown lists every
    hazard the system tracks. Incidents whose type cannot be resolved are
    counted as "Unknown type" instead of being folded into Flood.
    """
    supabase = require_supabase()
    try:
        types = cast(List[Dict[str, Any]], supabase.table("disaster_types").select("name").execute().data or [])
        names = [t["name"] for t in types if t.get("name")]
        if year:
            rows = _year_incidents(supabase, year, "occurred_at, disaster_types(name)")
        else:
            rows = cast(List[Dict[str, Any]], supabase.table("incidents").select("disaster_types(name)").execute().data or [])
        counts: Dict[str, int] = defaultdict(int)
        for r in rows:
            dt = r.get("disaster_types") or {}
            counts[(dt.get("name") if isinstance(dt, dict) else None) or "Unknown type"] += 1
        total = sum(counts.values())
        ordered = names + [n for n in counts if n not in names]
        return [
            {
                "name": n,
                "value": counts.get(n, 0),
                "percent": round(counts.get(n, 0) / total * 100, 1) if total else 0.0,
                "color": DISASTER_TYPE_COLORS.get(n, "#94a3b8"),
            }
            for n in sorted(ordered, key=lambda n: (-counts.get(n, 0), ordered.index(n)))
        ]
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Analytics disaster types error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


MAX_DISPATCH_LATENCY_MIN = 7 * 24 * 60


@ttl_cache(ttl_seconds=30.0)
def _latency_rows() -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Missions with their assignments, and incident times: fetched once and
    shared by every year and agency calculation."""
    supabase = require_supabase()
    f_mis = _executor.submit(
        lambda: supabase.table("missions")
        .select("id, incident_id, mission_assignments(team_id, assigned_at, rescue_teams(agency))")
        .execute()
    )
    f_inc = _executor.submit(lambda: supabase.table("incidents").select("id, occurred_at").execute())
    return cast(List[Dict[str, Any]], f_mis.result().data or []), cast(List[Dict[str, Any]], f_inc.result().data or [])


def _dispatch_latencies(year: Optional[str] = None, excluded: Optional[Dict[str, int]] = None) -> List[Dict[str, Any]]:
    """Minutes from an incident occurring to each team's first assignment to it.

    Source: missions.incident_id -> incidents.occurred_at, and
    mission_assignments.assigned_at (+ rescue_teams.agency). Negative values
    (assignment recorded before the incident time) and values over 7 days are
    treated as data errors and excluded; when ``excluded`` is given, the number
    of excluded (incident, team) pairs per agency is written into it.
    """
    mission_rows, incident_rows = _latency_rows()
    occurred = {
        str(r["id"]): dt for r in incident_rows if (dt := _parse_iso_datetime(r.get("occurred_at")))
    }
    first: Dict[Tuple[str, str], Dict[str, Any]] = {}
    rejected: Dict[Tuple[str, str], str] = {}
    for m in mission_rows:
        t0 = occurred.get(str(m.get("incident_id")))
        if not t0 or (year and not _in_period(_myt(t0), year)):
            continue
        for a in m.get("mission_assignments") or []:
            if not isinstance(a, dict):
                continue
            t1 = _parse_iso_datetime(a.get("assigned_at"))
            team = a.get("rescue_teams") or {}
            agency = team.get("agency") if isinstance(team, dict) else None
            if not t1 or not agency:
                continue
            minutes = (t1 - t0).total_seconds() / 60.0
            key = (str(m.get("incident_id")), str(a.get("team_id")))
            if not 0 <= minutes <= MAX_DISPATCH_LATENCY_MIN:
                rejected[key] = agency
                continue
            if key not in first or minutes < first[key]["minutes"]:
                first[key] = {"agency": agency, "minutes": minutes, "occurred_at": t0}
    if excluded is not None:
        for key, agency in rejected.items():
            if key not in first:
                excluded[agency] = excluded.get(agency, 0) + 1
    return list(first.values())


AGENCIES = ["SMART", "BOMBA", "APM", "PDRM", "ATM"]


@ttl_cache(ttl_seconds=60.0)
def get_agency_response_times(year: Optional[str] = None) -> List[Dict[str, Any]]:
    """Average dispatch latency per agency; avg_mins is null when an agency has no measurements."""
    try:
        by_agency: Dict[str, List[float]] = defaultdict(list)
        excluded: Dict[str, int] = {}
        for d in _dispatch_latencies(year, excluded):
            by_agency[d["agency"]].append(d["minutes"])
        agencies = AGENCIES + sorted(a for a in set(by_agency) | set(excluded) if a not in AGENCIES)
        return [
            {
                "agency": ag,
                "avg_mins": round(sum(by_agency[ag]) / len(by_agency[ag])) if by_agency[ag] else None,
                "samples": len(by_agency[ag]),
                # assignments made before the incident time or > 7 days after it (not averaged)
                "excluded": excluded.get(ag, 0),
            }
            for ag in agencies
        ]
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Analytics agency response times error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


MALAYSIA_ALL_STATES = [
    "Johor",
    "Kedah",
    "Kelantan",
    "Melaka",
    "Negeri Sembilan",
    "Pahang",
    "Perak",
    "Perlis",
    "Pulau Pinang",
    "Sabah",
    "Sarawak",
    "Selangor",
    "Terengganu",
    "W.P. Kuala Lumpur",
    "W.P. Labuan",
    "W.P. Putrajaya",
]


def _state_key(raw: Any) -> str:
    s = re.sub(r"[.,]", " ", str(raw or "").lower())
    s = re.sub(r"\b(wilayah persekutuan|federal territory( of)?|w p|wp)\b", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return {"penang": "pulau pinang", "malacca": "melaka"}.get(s, s)


_STATE_BY_KEY = {_state_key(s): s for s in MALAYSIA_ALL_STATES}
SEVERITY_RANK = {"Critical": 4, "High": 3, "Medium": 2, "Low": 1}


def _worst(a: Optional[str], b: Optional[str]) -> Optional[str]:
    return a if SEVERITY_RANK.get(a or "", 0) >= SEVERITY_RANK.get(b or "", 0) else b


@ttl_cache(ttl_seconds=15.0)
def get_state_heatmap(year: str = "2026") -> List[Dict[str, Any]]:
    """Per state (and district) for the year: incident count, worst severity,
    reported affected population, % resolved, and mean hours from occurrence to
    resolution (resolved incidents only). Unknown values are null, not estimated."""
    supabase = require_supabase()
    try:
        rows = _year_incidents(
            supabase, year,
            "state, district, severity, occurred_at, resolved_at, status, affected_population, field_verification",
        )
        stats: Dict[str, Dict[str, Any]] = {}
        for r in rows:
            st = _STATE_BY_KEY.get(_state_key(r.get("state")), str(r.get("state") or "State not recorded").strip())
            dist = str(r.get("district") or "District not recorded").strip()
            s_ = stats.setdefault(st, {"count": 0, "resolved": 0, "affected": 0, "severity": None, "hours": [], "districts": {}})
            d_ = s_["districts"].setdefault(dist, {"count": 0, "affected": 0, "severity": None})
            pop = _reported_affected(r)
            sev = r.get("severity")
            s_["count"] += 1
            s_["affected"] += pop
            s_["severity"] = _worst(s_["severity"], sev)
            d_["count"] += 1
            d_["affected"] += pop
            d_["severity"] = _worst(d_["severity"], sev)
            if r.get("status") in ("Resolved", "Closed"):
                s_["resolved"] += 1
                t_end = _parse_iso_datetime(r.get("resolved_at"))
                if t_end and t_end >= r["_dt"]:
                    s_["hours"].append((t_end - r["_dt"]).total_seconds() / 3600.0)

        results: List[Dict[str, Any]] = []
        for st in list(MALAYSIA_ALL_STATES) + [s for s in stats if s not in MALAYSIA_ALL_STATES]:
            s_ = stats.get(st)
            if not s_:
                results.append({
                    "state": st, "count": 0, "severity": None, "affected_population": 0,
                    "resolved_pct": None, "avg_resolution_hours": None, "districts": [],
                })
                continue
            results.append({
                "state": st,
                "count": s_["count"],
                "severity": s_["severity"],
                "affected_population": s_["affected"],
                "resolved_pct": round(s_["resolved"] / s_["count"] * 100, 1),
                "avg_resolution_hours": round(sum(s_["hours"]) / len(s_["hours"]), 1) if s_["hours"] else None,
                "districts": [
                    {"district": d, "count": v["count"], "severity": v["severity"], "affected_population": v["affected"]}
                    for d, v in sorted(s_["districts"].items(), key=lambda kv: -kv[1]["count"])
                ],
            })
        results.sort(key=lambda x: (not x["count"], x["state"]))
        return results
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Analytics state heatmap error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


def _pct_change(cur: float, prev: float) -> Optional[float]:
    return round((cur - prev) / prev * 100, 1) if prev else None


@ttl_cache(ttl_seconds=15.0)
def get_analytics_summary(year: str = "2026") -> Dict[str, Any]:
    """Period KPIs compared with the previous period (year or monsoon season).
    Comparisons are null when the previous period has no data; nothing is estimated."""
    supabase = require_supabase()
    prior = prior_period(year)

    def _year_stats(y: str) -> Dict[str, Any]:
        rows = _year_incidents(supabase, y, "occurred_at, status, affected_population, field_verification")
        total = len(rows)
        resolved = sum(1 for r in rows if r.get("status") in ("Resolved", "Closed"))
        lat = [d["minutes"] for d in _dispatch_latencies(y)]
        return {
            "total": total,
            "resolved": resolved,
            "rate": round(resolved / total * 100) if total else None,
            "affected": sum(_reported_affected(r) for r in rows),
            "resp": round(sum(lat) / len(lat)) if lat else None,
            "resp_samples": len(lat),
        }

    f_cur, f_prev = _outer.submit(_year_stats, year), _outer.submit(_year_stats, prior)
    cur, prev = f_cur.result(), f_prev.result()
    cur_total = float(cur["total"])
    prev_total = float(prev["total"])
    cur_rate = cur.get("rate")
    prev_rate = prev.get("rate")
    cur_resp = cur.get("resp")
    prev_resp = prev.get("resp")
    return {
        "year": str(year),
        "comparison_year": prior,
        "period_label": period_short_label(year),
        "comparison_label": period_short_label(prior),
        "total_incidents": cur["total"],
        "total_resolved": cur["resolved"],
        "resolution_rate": cur["rate"],
        "total_affected_reported": cur["affected"],
        "avg_response_time_min": cur["resp"],
        "response_samples": cur["resp_samples"],
        "incident_trend_pct": _pct_change(cur_total, prev_total),
        "resolution_rate_improvement_pct": (
            round(float(cur_rate) - float(prev_rate), 1) if cur_rate is not None and prev_rate is not None else None
        ),
        "response_time_delta_min": (
            int(cur_resp) - int(prev_resp) if cur_resp is not None and prev_resp is not None else None
        ),
    }
