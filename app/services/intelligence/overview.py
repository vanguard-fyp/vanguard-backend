"""Disaster Intelligence overview: incidents + latest assessment + stable ranking."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from app.services.base import require_supabase
from app.services.intelligence import repository as repo
from app.services.intelligence.contract import (
    IntelligenceOverview,
    IntelligenceOverviewItem,
)

_ACTIVE_EXCLUDED = ("Resolved", "Rejected", "Archived")


def _ts(value: Any) -> str:
    return str(value or "")


def rank_items(
    incidents: list[dict[str, Any]], assessments: dict[str, dict[str, Any]]
) -> list[tuple[dict[str, Any], dict[str, Any] | None, int | None]]:
    """Return (incident, assessment, rank) in display order.

    Ranked = incidents whose latest assessment is usable and has a priority score,
    ordered by priority desc, confidence desc, occurred_at asc, display_id asc
    (fully deterministic). Others follow, newest first, without a rank.
    """
    ranked: list[tuple[dict[str, Any], dict[str, Any]]] = []
    others: list[tuple[dict[str, Any], dict[str, Any] | None]] = []
    for inc in incidents:
        a = assessments.get(str(inc.get("id")))
        if a and a.get("status") in repo.USABLE_STATUSES and a.get("priority_score") is not None:
            ranked.append((inc, a))
        else:
            others.append((inc, a))
    ranked.sort(
        key=lambda pair: (
            -float(pair[1].get("priority_score") or 0),
            -int(pair[1].get("confidence_score") or 0),
            _ts(pair[0].get("occurred_at")),
            str(pair[0].get("display_id") or pair[0].get("id")),
        )
    )
    others.sort(key=lambda pair: (_ts(pair[0].get("occurred_at")), str(pair[0].get("id"))), reverse=True)
    out: list[tuple[dict[str, Any], dict[str, Any] | None, int | None]] = [
        (inc, a, i + 1) for i, (inc, a) in enumerate(ranked)
    ]
    out.extend((inc, a, None) for inc, a in others)
    return out


def _state(a: dict[str, Any] | None) -> str:
    if not a:
        return "not_analysed"
    status = str(a.get("status"))
    return status if status != "superseded" else "completed"


def get_overview(status_filter: str = "active", limit: int = 25, offset: int = 0) -> IntelligenceOverview:
    supabase = require_supabase()
    q = supabase.table("incidents").select(
        "id, display_id, title, location, state, district, severity, disaster_level, status, "
        "occurred_at, affected_population, casualties_count, field_verification, lat, lng, "
        "ai_priority_score, disaster_types(name)"
    )
    if status_filter == "active":
        for st in _ACTIVE_EXCLUDED:
            q = q.neq("status", st)
    elif status_filter == "resolved":
        q = q.eq("status", "Resolved")
    else:
        q = q.neq("status", "Archived")
    rows = list(q.execute().data or [])
    for r in rows:
        dt = r.pop("disaster_types", None)
        r["type"] = dt.get("name") if isinstance(dt, dict) else r.get("type")
    latest = repo.latest_usable_for_incidents(supabase, [str(r["id"]) for r in rows])
    ordered = rank_items(rows, latest)
    window = ordered[offset: offset + limit]
    items = [
        IntelligenceOverviewItem(
            incident=inc,
            assessment=repo.to_model(a),
            priority_rank=rank,
            analysis_state=_state(a),  # type: ignore[arg-type]
        )
        for inc, a, rank in window
    ]
    return IntelligenceOverview(
        items=items,
        total=len(ordered),
        limit=limit,
        offset=offset,
        generated_at=datetime.now(UTC).isoformat(),
    )


def get_rank(incident_id: str) -> tuple[int | None, int]:
    """Priority rank of one incident among active incidents, and the ranked count."""
    ov = get_overview("active", limit=10_000, offset=0)
    ranked = [i for i in ov.items if i.priority_rank is not None]
    for item in ranked:
        if str(item.incident.get("id")) == str(incident_id):
            return item.priority_rank, len(ranked)
    return None, len(ranked)


__all__ = ["get_overview", "get_rank", "rank_items"]
