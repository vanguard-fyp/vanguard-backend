"""Wider events: related incidents that together are bigger than any one of them.

Each incident is scored on its own, so a monsoon flood reported as six Level 1
incidents across three states can rank "low" six times while the event as a
whole is a federal-level emergency. This module groups such incidents and
scores the group, so the combined picture is visible. It is advisory: it never
changes any incident, its declared level or its own score.

Grouping (deterministic, single-linkage):
  two active incidents are linked when they are the same kind of hazard
  (flood and flash flood count as one kind), happened within LINK_HOURS of each
  other and are within LINK_KM of each other. Linked chains form one event.

Suggested level from the event's spread (Arahan NADMA No. 1 tiers, which
replaced MKN Directive No. 20 in August 2024):
  more than one state → Level 3: Federal; more than one district → Level 2: State;
  otherwise Level 1: District. ``under_declared`` is set when the highest level
  declared on any member is below this. Spread is only one of the directive's
  criteria (it also weighs complexity, damage, local resources and response
  time), so this is a suggestion for the officer, never a declaration.

Combined priority: the same weighted risk model as single incidents
(agent/nodes/risk), fed with the event's totals: highest severity, summed
affected people and casualties, worst damage, lowest accessibility, and the
urgency of the suggested level.
"""

from __future__ import annotations

import math
from datetime import datetime, timezone
from typing import Any

from app.core.logger import logger
from app.services.base import require_supabase
from app.services.intelligence import repository as repo
from app.services.intelligence.hazard_evidence import FAMILY_LABEL, hazard_family

LINK_KM = 150.0
LINK_HOURS = 72.0
_ACTIVE_EXCLUDED = ("Resolved", "Rejected", "Archived")
_SEVERITY_RANK = {"Low": 1, "Medium": 2, "High": 3, "Critical": 4}
_DAMAGE_RANK = {"None": 0, "Minor": 1, "Moderate": 2, "Severe": 3}
_LEVELS = ("Level 1: District", "Level 2: State", "Level 3: Federal")
_LEVEL_URGENCY = {"Level 3: Federal": "Critical", "Level 2: State": "High", "Level 1: District": "Medium"}
# Flood and flash flood are one kind of event for grouping.
_GROUP_OF = {"flash_flood": "flood"}


def _ts(v: Any) -> datetime | None:
    try:
        d = datetime.fromisoformat(str(v).replace("Z", "+00:00"))
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None


def _km(a: dict[str, Any], b: dict[str, Any]) -> float:
    la1, lo1, la2, lo2 = map(math.radians, (float(a["lat"]), float(a["lng"]), float(b["lat"]), float(b["lng"])))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 2 * 6371.0 * math.asin(math.sqrt(h))


def _level_rank(level: Any) -> int:
    text = str(level or "")
    return next((i for i, lv in enumerate(_LEVELS) if text.startswith(lv[:7])), -1)


def group_incidents(incidents: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    """Groups of 2+ related incidents (pure; see module docstring)."""
    usable = [
        i for i in incidents
        if i.get("lat") is not None and i.get("lng") is not None and _ts(i.get("occurred_at")) is not None
    ]
    parent = list(range(len(usable)))

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    kinds = [_GROUP_OF.get(hazard_family(i.get("type")), hazard_family(i.get("type"))) for i in usable]
    times = [_ts(i.get("occurred_at")) for i in usable]
    for a in range(len(usable)):
        for b in range(a + 1, len(usable)):
            if kinds[a] != kinds[b] or kinds[a] == "other":
                continue
            if abs((times[a] - times[b]).total_seconds()) > LINK_HOURS * 3600:  # type: ignore[operator]
                continue
            if _km(usable[a], usable[b]) <= LINK_KM:
                parent[find(a)] = find(b)
    groups: dict[int, list[dict[str, Any]]] = {}
    for i, inc in enumerate(usable):
        groups.setdefault(find(i), []).append(inc)
    return [g for g in groups.values() if len(g) >= 2]


def summarise_event(
    members: list[dict[str, Any]], assessments: dict[str, dict[str, Any]], score: bool = True
) -> dict[str, Any]:
    """Totals, suggested level and combined priority for one group (pure apart from the risk model).

    ``score=False`` skips the combined risk score (``combined_priority`` is None):
    running the risk model per group is the slow part, and callers that only
    need the spread / under-declared check do not use it.
    """
    from agent.agents.risk_agent import run_risk_assessment

    states = sorted({str(m.get("state")) for m in members if m.get("state")})
    districts = sorted({f"{m.get('district')}, {m.get('state')}" for m in members if m.get("district")})
    suggested = _LEVELS[2] if len(states) > 1 else (_LEVELS[1] if len(districts) > 1 else _LEVELS[0])
    declared_rank = max((_level_rank(m.get("disaster_level")) for m in members), default=-1)
    declared = _LEVELS[declared_rank] if declared_rank >= 0 else None

    people = 0
    counted = modelled = unknown = 0
    for m in members:
        reported = m.get("affected_population")
        a = assessments.get(str(m.get("id"))) or {}
        if isinstance(reported, (int, float)) and reported > 0:
            people += int(reported)
            counted += 1
        elif isinstance(a.get("estimated_affected_population"), (int, float)):
            people += int(a["estimated_affected_population"])
            modelled += 1
        else:
            unknown += 1
    casualties = sum(int(m.get("casualties_count") or 0) for m in members)
    severities: list[str] = [str(m["severity"]) for m in members if m.get("severity") in _SEVERITY_RANK]
    damages: list[str] = [str(m["infrastructure_damage"]) for m in members if m.get("infrastructure_damage") in _DAMAGE_RANK]
    severity = max(severities, key=_SEVERITY_RANK.__getitem__, default=None)
    damage = max(damages, key=_DAMAGE_RANK.__getitem__, default=None)
    access = [m["accessibility_score"] for m in members if isinstance(m.get("accessibility_score"), (int, float))]
    singles = [float(a["priority_score"]) for a in (assessments.get(str(m.get("id"))) or {} for m in members)
               if a.get("priority_score") is not None]

    inputs: dict[str, Any] = {"urgency": _LEVEL_URGENCY[suggested], "hazard": members[0].get("type")}
    if severity:
        inputs["severity"] = severity
    if people:
        inputs["affected_population"] = people
    if casualties:
        inputs["casualties_count"] = casualties
    if damage:
        inputs["infrastructure_damage"] = damage
    if access:
        inputs["accessibility_score"] = min(access)
    combined = None
    if score:
        try:
            combined = run_risk_assessment(inputs, incident_id=None).priority_score
        except Exception as exc:  # noqa: BLE001
            logger.warning("wider event scoring failed: %s", exc)

    family = hazard_family(members[0].get("type"))
    kind = FAMILY_LABEL.get(_GROUP_OF.get(family, family), "Hazard")
    times = sorted(t for t in (_ts(m.get("occurred_at")) for m in members) if t)
    members_sorted = sorted(members, key=lambda m: str(m.get("occurred_at") or ""))
    return {
        "id": "evt:" + ",".join(sorted(str(m.get("id")) for m in members)),
        "hazard": kind,
        "title": f"{kind} across {len(states)} state{'s' if len(states) != 1 else ''}" if len(states) > 1
                 else f"{kind} across {len(districts)} districts in {states[0] if states else 'one state'}",
        "incident_count": len(members),
        "incidents": [
            {"id": m.get("id"), "display_id": m.get("display_id"), "title": m.get("title"), "district": m.get("district"),
             "state": m.get("state"), "severity": m.get("severity"), "disaster_level": m.get("disaster_level"),
             "priority_score": (assessments.get(str(m.get("id"))) or {}).get("priority_score")}
            for m in members_sorted
        ],
        "states": states,
        "districts": districts,
        "first_reported_at": times[0].isoformat() if times else None,
        "last_reported_at": times[-1].isoformat() if times else None,
        "affected_people": people or None,
        "affected_basis": {"reported": counted, "modelled": modelled, "unknown": unknown},
        "casualties": casualties,
        "highest_severity": severity,
        "combined_priority": combined,
        "highest_single_priority": max(singles) if singles else None,
        "declared_level": declared,
        "suggested_level": suggested,
        "under_declared": declared_rank < _level_rank(suggested),
        "rule": (f"Grouped: same hazard, within {LINK_KM:g} km and {LINK_HOURS:g} h of another member. "
                 "Suggested level from spread: several states → Level 3, several districts → Level 2."),
        "advisory_only": True,
    }


def _load(supabase: Any) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
    q = supabase.table("incidents").select(
        "id, display_id, title, state, district, severity, disaster_level, status, occurred_at, lat, lng, "
        "affected_population, casualties_count, infrastructure_damage, accessibility_score, disaster_types(name)"
    )
    for st in _ACTIVE_EXCLUDED:
        q = q.neq("status", st)
    rows = list(q.execute().data or [])
    for r in rows:
        dt = r.pop("disaster_types", None)
        r["type"] = dt.get("name") if isinstance(dt, dict) else r.get("type")
    latest = repo.latest_usable_for_incidents(supabase, [str(r["id"]) for r in rows])
    usable = {k: v for k, v in latest.items() if v.get("status") in repo.USABLE_STATUSES}
    return rows, usable


def list_events(score: bool = True) -> list[dict[str, Any]]:
    """All current wider events, most urgent first (``score`` as in :func:`summarise_event`)."""
    rows, assessments = _load(require_supabase())
    events = [summarise_event(g, assessments, score=score) for g in group_incidents(rows)]
    events.sort(key=lambda e: (not e["under_declared"], -(e["combined_priority"] or 0), -e["incident_count"]))
    return events


def event_for_incident(supabase: Any, incident_id: str) -> dict[str, Any] | None:
    """The wider event this incident belongs to, if any (never raises)."""
    try:
        rows, assessments = _load(supabase)
        for g in group_incidents(rows):
            if any(str(m.get("id")) == incident_id for m in g):
                return summarise_event(g, assessments)
    except Exception as exc:  # noqa: BLE001
        logger.warning("wider event lookup failed for %s: %s", incident_id, exc)
    return None


__all__ = ["group_incidents", "summarise_event", "list_events", "event_for_incident", "LINK_KM", "LINK_HOURS"]
