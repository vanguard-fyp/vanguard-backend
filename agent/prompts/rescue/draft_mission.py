"""Prompt builder for drafting a rescue mission title + objective (Req 3.6).

The LLM is used for **reasoning text only** — it writes a short, human-readable
mission title and objective statement for the recommended team / incident pair.
It never computes personnel, scores, distances, or any numeric field; those are
all derived deterministically in code.
"""

from __future__ import annotations

from typing import Any


def build_draft_mission_prompt(incident: dict[str, Any], team: dict[str, Any]) -> str:
    """Build the prompt asking the model for a mission title + objective.

    Args:
        incident: The incident the mission responds to.
        team: The recommended rescue team.

    Returns:
        A plain-text prompt. All numeric decisions stay in code; the model is
        asked only for a concise title and objective sentence.
    """
    incident_title = incident.get("title") or incident.get("name") or "Unnamed incident"
    incident_type = (
        incident.get("type")
        or incident.get("hazard")
        or incident.get("disaster_type")
        or "disaster"
    )
    severity = incident.get("severity") or incident.get("priority") or "Unknown"
    location = (
        incident.get("district")
        or incident.get("location")
        or incident.get("state")
        or "the affected area"
    )
    team_name = team.get("name") or team.get("team_name") or "the rescue team"
    specialization = (
        team.get("specialization")
        or team.get("capability")
        or team.get("team_type")
        or "general rescue"
    )

    return (
        "You are drafting a concise rescue mission brief for an emergency "
        "operations centre. Write a short mission TITLE (max ~12 words) and a "
        "one-to-two sentence mission OBJECTIVE describing what the assigned "
        "rescue team should accomplish.\n\n"
        "Do NOT invent numbers (no personnel counts, distances, times or "
        "scores) — focus on the operational intent only.\n\n"
        f"Incident: {incident_title}\n"
        f"Incident type: {incident_type}\n"
        f"Severity: {severity}\n"
        f"Location: {location}\n"
        f"Assigned team: {team_name}\n"
        f"Team specialization: {specialization}\n\n"
        "Return the title and objective as plain text."
    )


__all__ = ["build_draft_mission_prompt"]
