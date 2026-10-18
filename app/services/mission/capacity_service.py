"""Authoritative rescue-team capacity calculation (single source of truth).

Used by: the rescue-team list (Rescue Operations), the dashboard capacity
widget, the Rescue Coordination agent's candidate filter, and — re-implemented
line-for-line in SQL — the ``commit_team_assignments`` dispatch function
(supabase/migrations/20261010_ai_pipeline_dispatch_media.sql).

Definitions
===========
* **Active assignment**: a ``mission_assignments`` row whose status is in
  :data:`ACTIVE_ASSIGNMENT_STATUSES` and whose mission is not
  Completed/Aborted (:data:`CLOSED_MISSION_STATUSES`).
* **Committed personnel** of a team: the sum of ``assigned_personnel`` over its
  own active assignments. A legacy assignment without ``assigned_personnel``
  counts as the whole team (conservative — never over-commit) and is reported
  in ``unsized_assignments``.
* **Eligible**: ``is_active`` and status is not ``Off Duty``. Ineligible teams
  have 0 available personnel but keep their totals for reporting.
* **Available personnel** = ``max(0, personnel_count - committed)`` for eligible
  teams, else 0. Committed is capped at the team size when reporting, so a team
  is never double-counted across concurrent assignments in aggregates.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from typing import Any

ACTIVE_ASSIGNMENT_STATUSES: frozenset[str] = frozenset(
    {"Assigned", "Accepted", "En Route", "On Scene"}
)
CLOSED_MISSION_STATUSES: frozenset[str] = frozenset({"Completed", "Aborted"})
INELIGIBLE_TEAM_STATUSES: frozenset[str] = frozenset({"Off Duty"})


def _int(value: Any, default: int = 0) -> int:
    if isinstance(value, bool):
        return default
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def is_assignment_active(
    assignment: dict[str, Any], mission_status_by_id: dict[str, str]
) -> bool:
    """True when the assignment still commits personnel."""
    if str(assignment.get("status") or "") not in ACTIVE_ASSIGNMENT_STATUSES:
        return False
    mission_status = mission_status_by_id.get(str(assignment.get("mission_id")))
    # Unknown mission status (mission row not loaded) is treated as open so we
    # never under-count commitments.
    return mission_status not in CLOSED_MISSION_STATUSES


def compute_team_capacity(
    teams: Iterable[dict[str, Any]],
    assignments: Iterable[dict[str, Any]],
    mission_status_by_id: dict[str, str] | None = None,
) -> dict[str, dict[str, Any]]:
    """Return ``{team_id: capacity}`` for every team.

    Each capacity dict contains: ``total_personnel``, ``committed_personnel``,
    ``available_personnel``, ``active_assignment_count``, ``active_mission_ids``,
    ``eligible``, ``ineligible_reason``, ``unsized_assignments``.
    """
    statuses = mission_status_by_id or {}
    by_team: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for a in assignments:
        team_id = a.get("team_id")
        if team_id is not None and is_assignment_active(a, statuses):
            by_team[str(team_id)].append(a)

    result: dict[str, dict[str, Any]] = {}
    for team in teams:
        team_id = str(team.get("id"))
        total = max(0, _int(team.get("personnel_count")))
        active = by_team.get(team_id, [])
        committed = 0
        unsized = 0
        for a in active:
            sized = a.get("assigned_personnel")
            if sized is None:
                unsized += 1
                committed += total
            else:
                committed += max(0, _int(sized))
        committed_capped = min(committed, total)

        reason: str | None = None
        if team.get("is_active") is False:
            reason = "inactive"
        elif str(team.get("status") or "") in INELIGIBLE_TEAM_STATUSES:
            reason = "off_duty"
        eligible = reason is None
        available = max(0, total - committed) if eligible else 0

        result[team_id] = {
            "total_personnel": total,
            "committed_personnel": committed_capped,
            "available_personnel": available,
            "active_assignment_count": len(active),
            "active_mission_ids": sorted({str(a.get("mission_id")) for a in active}),
            "eligible": eligible,
            "ineligible_reason": reason,
            "unsized_assignments": unsized,
            "over_committed": committed > total,
        }
    return result


def aggregate_by_agency(
    teams: Iterable[dict[str, Any]], capacity: dict[str, dict[str, Any]]
) -> dict[str, dict[str, int]]:
    """Sum capacity per agency (dashboard). Inactive teams are excluded."""
    out: dict[str, dict[str, int]] = defaultdict(
        lambda: {"total": 0, "deployed": 0, "available": 0, "unavailable": 0}
    )
    for team in teams:
        if team.get("is_active") is False:
            continue
        cap = capacity.get(str(team.get("id")))
        if cap is None:
            continue
        agency = str(team.get("agency") or "OTHER")
        bucket = out[agency]
        bucket["total"] += cap["total_personnel"]
        bucket["deployed"] += cap["committed_personnel"]
        bucket["available"] += cap["available_personnel"]
        bucket["unavailable"] += (
            cap["total_personnel"] - cap["committed_personnel"] - cap["available_personnel"]
        )
    return dict(out)


def load_capacity_snapshot(supabase: Any) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
    """Load teams + open assignments (with their mission status) and compute capacity.

    Teams and assignments are fetched at the same time, and each assignment
    carries its mission's status through an embedded select, so the snapshot
    costs one round trip instead of three."""
    from app.services.base import run_parallel

    teams_res, assign_res = run_parallel(
        lambda: supabase.table("rescue_teams").select("*").execute(),
        lambda: supabase.table("mission_assignments")
        .select("*, missions(id, status)")
        .in_("status", sorted(ACTIVE_ASSIGNMENT_STATUSES))
        .execute(),
    )
    teams = list(teams_res.data or [])
    assignments: list[dict[str, Any]] = []
    statuses: dict[str, str] = {}
    for row in assign_res.data or []:
        a = dict(row)
        mission = a.pop("missions", None)
        if isinstance(mission, dict) and a.get("mission_id"):
            statuses[str(a["mission_id"])] = str(mission.get("status") or "")
        assignments.append(a)
    return teams, compute_team_capacity(teams, assignments, statuses)


__all__ = [
    "ACTIVE_ASSIGNMENT_STATUSES",
    "CLOSED_MISSION_STATUSES",
    "compute_team_capacity",
    "aggregate_by_agency",
    "load_capacity_snapshot",
    "is_assignment_active",
]
