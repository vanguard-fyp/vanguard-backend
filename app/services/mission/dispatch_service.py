"""Human-approved, capacity-checked, atomic mission dispatch.

All writes go through the PL/pgSQL functions ``dispatch_mission`` and
``commit_team_assignments`` (migration 20261010_ai_pipeline_dispatch_media.sql),
which lock the involved teams, re-check capacity at commit time and either
commit everything (mission, one assignment row per team with its own
personnel count and selection source, team status, incident status, audit
log) or nothing.

This module only validates input shape, enforces approval, and maps database
errors to user-facing HTTP errors.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import HTTPException

from app.core.cache import clear_cache
from app.core.logger import logger
from app.models.mission import AddTeamsRequest, MissionDispatchRequest, TeamSelection
from app.services.base import require_supabase

_ERR = re.compile(r"(DISPATCH_[A-Z_]+)(?::([^\s\"',}]+))?")

_MESSAGES = {
    "DISPATCH_APPROVAL_REQUIRED": (403, "Dispatch requires explicit approval by an authorised officer."),
    "DISPATCH_NO_TEAMS": (422, "Select at least one team."),
    "DISPATCH_DUPLICATE_TEAM": (422, "A team was selected more than once."),
    "DISPATCH_INVALID_PERSONNEL": (422, "Each team needs a personnel count of at least 1."),
    "DISPATCH_INVALID_SOURCE": (422, "Invalid selection source."),
    "DISPATCH_TEAM_NOT_FOUND": (404, "A selected team no longer exists."),
    "DISPATCH_TEAM_INELIGIBLE": (409, "A selected team is inactive or off duty."),
    "DISPATCH_TEAM_ALREADY_ON_MISSION": (409, "A selected team is already assigned to this mission."),
    "DISPATCH_INSUFFICIENT_CAPACITY": (409, "A selected team no longer has enough available personnel."),
    "DISPATCH_MISSION_NOT_FOUND": (404, "Mission not found."),
    "DISPATCH_MISSION_CLOSED": (409, "The mission is already completed or aborted."),
    "DISPATCH_INCIDENT_NOT_FOUND": (404, "Incident not found."),
    "DISPATCH_INCIDENT_CLOSED": (409, "The incident is resolved, rejected or archived."),
}


def _validate_teams(teams: list[TeamSelection]) -> None:
    ids = [t.team_id for t in teams]
    if len(set(ids)) != len(ids):
        raise HTTPException(status_code=422, detail="A team was selected more than once.")


def map_db_error(exc: Exception) -> HTTPException:
    text = str(exc)
    if "Could not find the function" in text or "PGRST202" in text:
        return HTTPException(
            status_code=503,
            detail="Dispatch is unavailable: database migration 20261010_ai_pipeline_dispatch_media.sql has not been applied.",
        )
    m = _ERR.search(text)
    if m:
        code, arg = m.group(1), m.group(2)
        status, msg = _MESSAGES.get(code, (409, "Dispatch was rejected."))
        detail: dict[str, Any] = {"code": code, "message": msg}
        if code == "DISPATCH_INSUFFICIENT_CAPACITY" and arg:
            parts = text[m.start():].split(":")
            if len(parts) >= 4:
                detail.update({"team_id": parts[1], "requested": _int(parts[2]), "available": _int(parts[3])})
        elif arg:
            detail["team_id"] = arg
        return HTTPException(status_code=status, detail=detail)
    logger.error("dispatch failed: %s", exc)
    return HTTPException(status_code=500, detail="Dispatch failed; no changes were made.")


def _int(text: str) -> int | None:
    digits = re.sub(r"\D", "", text or "")
    return int(digits) if digits else None


def _rpc(name: str, params: dict[str, Any]) -> Any:
    supabase = require_supabase()
    try:
        res = supabase.rpc(name, params).execute()
    except Exception as exc:  # noqa: BLE001
        raise map_db_error(exc) from exc
    return res.data


def dispatch(req: MissionDispatchRequest, approver: dict[str, Any]) -> dict[str, Any]:
    if not req.approval.confirmed:
        raise HTTPException(status_code=403, detail="Dispatch requires explicit approval by an authorised officer.")
    _validate_teams(req.teams)
    payload = {
        "title": req.title.strip(),
        "incident_id": req.incident_id,
        "priority": req.priority,
        "objective": req.objective.strip()
        + (f"\n\n[Approval note] {req.approval.note.strip()}" if req.approval.note else ""),
        "estimated_completion": (datetime.now(UTC) + timedelta(hours=req.duration_hours)).isoformat(),
        "recommended_personnel": req.recommended_personnel,
        "idempotency_key": req.idempotency_key,
        "source_assessment_id": req.source_assessment_id,
        "approver_id": str(approver["id"]),
        "approver_name": approver.get("name"),
        "approver_role": approver.get("role"),
        "teams": [t.model_dump() for t in req.teams],
    }
    data = _rpc("dispatch_mission", {"p_payload": payload})
    clear_cache()
    return data if isinstance(data, dict) else {"result": data}


def add_teams(mission_id: str, req: AddTeamsRequest, approver: dict[str, Any]) -> dict[str, Any]:
    if not req.approval.confirmed:
        raise HTTPException(status_code=403, detail="Dispatch requires explicit approval by an authorised officer.")
    _validate_teams(req.teams)
    data = _rpc(
        "commit_team_assignments",
        {
            "p_mission_id": mission_id,
            "p_teams": [t.model_dump() for t in req.teams],
            "p_approver_id": str(approver["id"]),
            "p_approver_name": approver.get("name"),
            "p_approver_role": approver.get("role"),
        },
    )
    clear_cache()
    return data if isinstance(data, dict) else {"result": data}


__all__ = ["dispatch", "add_teams", "map_db_error"]
