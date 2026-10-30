"""Action drafts the copilot may prepare for an officer to approve.

The copilot never executes anything. When an officer asks it to *prepare*
something, the model fills an :class:`ActionDraft`; :func:`build_proposal`
checks every reference against the live data (the incident is active, the teams
are available, the target state and districts exist) and returns a proposal
the console shows as an editable card. Nothing happens until the officer
approves the card, and approval goes through the normal endpoints
(``POST /announcements``, ``POST /missions``, the SITREP download) with their
own permission checks, validation and audit trail.

A draft that cannot be resolved is not shown as a card; the copilot asks the
officer to clarify instead (``problem`` says what is missing).
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

ActionType = Literal["announcement", "mission", "sitrep"]
_SEVERITIES = ("Critical", "High", "Medium", "Low")
_CATEGORIES = ("Emergency Alert", "Evacuation Order", "Safety Announcement")
_DEFAULT_PERSONNEL = 4


class ActionDraft(BaseModel):
    """What the model fills when asked to prepare an action (all references by ID)."""

    type: ActionType = Field(
        description="announcement = public broadcast draft; mission = rescue mission draft; "
        "sitrep = situation report (PDF) for one incident."
    )
    incident: str | None = Field(None, description="Incident display ID (INC-…) the action is about.")
    title: str | None = Field(None, max_length=200)
    # announcement
    category: str | None = Field(None, description="Emergency Alert | Evacuation Order | Safety Announcement")
    severity: str | None = Field(None, description="Critical | High | Medium | Low")
    target_state: str | None = None
    target_districts: list[str] = Field(default_factory=list, max_length=20)
    content: str | None = Field(None, max_length=1500, description="Broadcast message for citizens.")
    # mission
    objective: str | None = Field(None, max_length=1000)
    team_ids: list[str] = Field(default_factory=list, max_length=5, description="Team display IDs (TEAM-…).")
    duration_hours: float | None = Field(None, gt=0, le=168)


def _match(rows: list[dict[str, Any]], ref: str | None) -> dict[str, Any] | None:
    """Find a record by display ID, id or exact name (case-insensitive)."""
    if not ref:
        return None
    key = ref.strip().lower()
    for r in rows:
        if key in {str(r.get(f) or "").strip().lower() for f in ("display_id", "id", "name")}:
            return r
    return None


def _choice(value: str | None, allowed: tuple[str, ...], default: str) -> str:
    for a in allowed:
        if value and value.strip().lower() == a.lower():
            return a
    return default


def _targets(state: str | None, districts: list[str]) -> tuple[dict[str, Any] | None, str | None]:
    from fastapi import HTTPException

    from app.services.announcement.announcement_service import canonicalise_targets

    try:
        t = canonicalise_targets("District" if districts else "State", state, districts)
    except HTTPException as exc:
        return None, str(exc.detail)
    return {"target_type": "District" if t["target_districts"] else "State", **t}, None


def build_proposal(draft: ActionDraft, ctx: dict[str, Any]) -> tuple[dict[str, Any] | None, str | None]:
    """Resolve a draft against live data. Returns (proposal, None) or (None, problem)."""
    active: list[dict[str, Any]] = ctx.get("active") or []
    incident = _match(active, draft.incident)
    if draft.incident and incident is None:
        return None, f"{draft.incident} is not an active incident."
    inc_ref = (
        {"incident_id": str(incident["id"]), "incident_display_id": incident.get("display_id"),
         "incident_title": incident.get("title")}
        if incident else {}
    )

    if draft.type == "sitrep":
        if incident is None:
            return None, "Which incident should the situation report cover?"
        return {"type": "sitrep", **inc_ref}, None

    if draft.type == "mission":
        if incident is None:
            return None, "Which incident is the mission for?"
        teams_ctx: list[dict[str, Any]] = ctx.get("available_teams") or []
        teams: list[dict[str, Any]] = []
        unknown: list[str] = []
        for ref in draft.team_ids:
            t = _match(teams_ctx, ref)
            if t is None:
                unknown.append(ref)
            elif all(x["team_id"] != str(t["id"]) for x in teams):
                teams.append({
                    "team_id": str(t["id"]), "display_id": t.get("display_id"), "name": t.get("name"),
                    "agency": t.get("agency"),
                    "personnel": int(t.get("personnel_count") or _DEFAULT_PERSONNEL),
                })
        if unknown:
            return None, f"Not an available team: {', '.join(unknown)}."
        if not teams:
            return None, "Which available team should take this mission?"
        objective = (draft.objective or "").strip()
        if len(objective) < 3:
            return None, "What is the mission objective?"
        return {
            "type": "mission", **inc_ref,
            "title": (draft.title or f"Response: {incident.get('title') or incident.get('display_id')}")[:200],
            "priority": _choice(draft.severity, _SEVERITIES, str(incident.get("severity") or "High")),
            "objective": objective,
            "duration_hours": draft.duration_hours or 6,
            "teams": teams,
        }, None

    # announcement
    content = (draft.content or "").strip()
    title = (draft.title or "").strip()
    if len(title) < 3 or not content:
        return None, "What should the broadcast say?"
    state = draft.target_state or (incident or {}).get("state")
    districts = draft.target_districts or ([incident["district"]] if incident and incident.get("district") else [])
    if not state:
        return None, "Which state (and districts) should receive the broadcast?"
    targets, problem = _targets(state, districts)
    if targets is None:
        return None, problem
    return {
        "type": "announcement", **inc_ref,
        "title": title[:200],
        "category": _choice(draft.category, _CATEGORIES, "Emergency Alert"),
        "severity": _choice(draft.severity, _SEVERITIES, "High"),
        "content": content,
        **targets,
    }, None


__all__ = ["ActionDraft", "ActionType", "build_proposal"]
