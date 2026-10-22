"""How well early warnings matched what actually happened.

A **warning** is one episode of a prediction key (``flood:Kedah``): its versions
from the first one until it expired, was dismissed or was promoted. A **real
event** is an incident officers confirmed (Verified, Responding, Resolved or
Archived), in the same state and hazard group, occurring between
``LEAD_TOLERANCE_HOURS`` before the warning started and the look-ahead window
after its last update.

* hit          — a warning followed by a real event
* false alarm  — a finished warning with no real event (dismissed ones are
                 counted here too, and also shown separately)
* miss         — a real event with no warning before it
* pending      — no event yet, but the warning is active or its window is still
                 open (not scored)

Scores: detection rate = hits / (hits + misses); false-alarm rate =
false alarms / (hits + false alarms). Accuracy depends on officers logging
real events as incidents: an unlogged flood makes its warning look false.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from statistics import median
from typing import Any

from app.services.base import require_supabase
from app.services.system.settings_service import setting

REAL_STATUSES = ("Verified", "Responding", "Resolved", "Archived")
ENDED = ("expired", "dismissed", "promoted")
LEAD_TOLERANCE_HOURS = 6.0  # a gauge alert can trail the first report slightly
# Flash floods and floods are judged together: a flood warning followed by a
# flash flood (or the reverse) is a correct call for the people affected.
GROUP = {"flash_flood": "flood"}


def _when(value: Any) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def _group(hazard: Any) -> str:
    from app.services.intelligence.hazard_evidence import hazard_family

    fam = hazard_family(str(hazard or ""))
    return GROUP.get(fam, fam)


def _state_key(state: Any) -> str:
    """Compare states loosely: "W.p. Kuala Lumpur" == "Wilayah Persekutuan Kuala Lumpur"."""
    text = " ".join(str(state or "").lower().replace(".", " ").split())
    for prefix in ("wilayah persekutuan ", "w p ", "wp "):
        if text.startswith(prefix):
            text = text[len(prefix):]
    return text


def _source(key: str) -> str:
    prefix = key.split(":", 1)[0]
    if prefix.startswith("observed_"):
        return "JPS gauges (observed)"
    if prefix == "gdacs":
        return "GDACS alerts"
    if prefix == "haze":
        return "Air-quality forecast"
    return "Weather forecast"


def episodes(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Group prediction versions into warning episodes. Pure."""
    by_key: dict[str, list[dict[str, Any]]] = {}
    for r in rows:
        if _when(r.get("generated_at")) is not None:
            by_key.setdefault(str(r.get("prediction_key")), []).append(r)
    out: list[dict[str, Any]] = []
    for key, versions in by_key.items():
        versions.sort(key=lambda r: (_when(r["generated_at"]), int(r.get("version") or 0)))
        current: list[dict[str, Any]] = []
        for r in versions:
            current.append(r)
            if r.get("status") in ENDED:
                out.append(_episode(key, current))
                current = []
        if current:
            out.append(_episode(key, current))
    return out


def _episode(key: str, versions: list[dict[str, Any]]) -> dict[str, Any]:
    first, last = versions[0], versions[-1]
    return {
        "prediction_key": key,
        "hazard_type": last.get("hazard_type"),
        "group": _group(last.get("hazard_type")),
        "state": last.get("state"),
        "district": last.get("district"),
        "source": _source(key),
        "start": _when(first["generated_at"]),
        "last": _when(last["generated_at"]),
        "status": last.get("status") or "active",
        "max_score": max(int(v.get("hazard_score") or 0) for v in versions),
        "promoted_incident_id": last.get("promoted_incident_id"),
    }


def evaluate(eps: list[dict[str, Any]], incidents: list[dict[str, Any]], *, window_hours: float,
             since: datetime, now: datetime | None = None) -> dict[str, Any]:
    """Score warning episodes against real incidents. Pure.

    A warning is only called a false alarm once its look-ahead window has
    passed: until then the event may still happen (or still be logged)."""
    now = now or datetime.now(UTC)
    window = timedelta(hours=window_hours)
    tol = timedelta(hours=LEAD_TOLERANCE_HOURS)
    events = [i for i in incidents if i.get("status") in REAL_STATUSES and _when(i.get("occurred_at"))]
    for e in events:
        e["_at"], e["_group"], e["_state"] = _when(e["occurred_at"]), _group(e.get("disaster_type")), _state_key(e.get("state"))

    def covers(ep: dict[str, Any], ev: dict[str, Any]) -> bool:
        if ep["group"] != ev["_group"] or _state_key(ep["state"]) != ev["_state"]:
            return False
        start: datetime = ep["start"]
        last: datetime = ep["last"]
        at: datetime = ev["_at"]
        return start - tol <= at <= last + window

    scored = [ep for ep in eps if ep["start"] >= since]
    rows: list[dict[str, Any]] = []
    for ep in scored:
        matched = [ev for ev in events if covers(ep, ev) or (ep["promoted_incident_id"]
                                                              and str(ev.get("id")) == str(ep["promoted_incident_id"]))]
        if matched:
            first = min(matched, key=lambda ev: ev["_at"])
            outcome, lead = "hit", round((first["_at"] - ep["start"]).total_seconds() / 3600, 1)
        else:
            open_window = ep["status"] == "active" or now < ep["last"] + window
            # An officer's dismissal is a judgement now; otherwise wait for the window.
            outcome = "false_alarm" if ep["status"] == "dismissed" or not open_window else "pending"
            lead = None
        rows.append({**ep, "outcome": outcome, "lead_hours": lead})
    misses = [ev for ev in events if ev["_at"] >= since and not any(covers(ep, ev) for ep in eps)]

    def score(items: list[dict[str, Any]], missed: list[dict[str, Any]]) -> dict[str, Any]:
        hits = [r for r in items if r["outcome"] == "hit"]
        fa = [r for r in items if r["outcome"] == "false_alarm"]
        leads = [r["lead_hours"] for r in hits if r["lead_hours"] is not None]
        h, m, f = len(hits), len(missed), len(fa)
        return {
            "warnings": len(items), "hits": h, "misses": m, "false_alarms": f,
            "dismissed": sum(1 for r in fa if r["status"] == "dismissed"),
            "pending": sum(1 for r in items if r["outcome"] == "pending"),
            "detection_rate": round(h / (h + m), 2) if h + m else None,
            "false_alarm_rate": round(f / (h + f), 2) if h + f else None,
            "median_lead_hours": round(median(leads), 1) if leads else None,
        }

    groups = sorted({r["group"] for r in rows} | {ev["_group"] for ev in misses})
    sources = sorted({r["source"] for r in rows})
    return {
        "overall": score(rows, misses),
        "by_hazard": [{"hazard": g, **score([r for r in rows if r["group"] == g],
                                            [ev for ev in misses if ev["_group"] == g])} for g in groups],
        # Misses cannot be blamed on a source, so per-source rows show warnings only.
        "by_source": [{"source": s, **score([r for r in rows if r["source"] == s], [])} for s in sources],
        "recent_misses": [
            {"incident_id": ev.get("id"), "title": ev.get("title"), "hazard": ev.get("disaster_type"),
             "state": ev.get("state"), "occurred_at": ev["_at"].isoformat()}
            for ev in sorted(misses, key=lambda ev: ev["_at"], reverse=True)[:10]
        ],
        "recent_false_alarms": [
            {"prediction_key": r["prediction_key"], "hazard": r["hazard_type"], "state": r["state"],
             "started_at": r["start"].isoformat(), "max_score": r["max_score"], "dismissed": r["status"] == "dismissed"}
            for r in sorted((r for r in rows if r["outcome"] == "false_alarm"), key=lambda r: r["start"], reverse=True)[:10]
        ],
    }


def accuracy_report(days: int = 30) -> dict[str, Any]:
    """Hits, misses and false alarms of early warnings over the last ``days``."""
    supabase = require_supabase()
    now = datetime.now(UTC)
    since = now - timedelta(days=days)
    window_hours = float(setting("PREDICTION_WINDOW_HOURS"))
    # Versions from a bit earlier so an episode that started inside the period is complete.
    rows = (
        supabase.table("hazard_predictions")
        .select("prediction_key, version, hazard_type, state, district, hazard_score, status, generated_at, promoted_incident_id")
        .gte("generated_at", (since - timedelta(days=7)).isoformat()).order("generated_at").limit(5000).execute()
    ).data or []
    incidents = (
        supabase.table("incidents").select("id, title, state, status, occurred_at, disaster_types(name)")
        .gte("occurred_at", (since - timedelta(hours=window_hours)).isoformat()).limit(5000).execute()
    ).data or []
    for i in incidents:
        i["disaster_type"] = (i.get("disaster_types") or {}).get("name")
    report = evaluate(episodes(rows), incidents, window_hours=window_hours, since=since, now=now)
    return {"days": days, "window_hours": window_hours, "generated_at": now.isoformat(), **report}


__all__ = ["accuracy_report", "episodes", "evaluate"]
