"""Prompt builder for drafting a CAP-style public advisory (Req 5.1, 5.2).

The LLM is used for **reasoning / natural-language generation only** — it writes
the human-readable advisory title and body, and classifies the advisory into the
allowed ``category`` and ``target_scope`` enums. It never produces scores,
distances, or any numeric field; those stay out of the model entirely.

The prompt asks for JSON matching the structured-output schema shape so the LLM
factory's JSON mode can validate it directly.
"""

from __future__ import annotations

from typing import Any


def _shelter_summary(shelters: list[dict[str, Any]] | None) -> str:
    """Render a short, human-readable summary of nearby shelter info."""
    if not shelters:
        return "No shelter information was supplied."
    lines: list[str] = []
    for shelter in shelters[:5]:
        name = shelter.get("name") or shelter.get("display_name") or "Unnamed shelter"
        category = shelter.get("category") or "Shelter"
        distance = shelter.get("distance_km")
        if isinstance(distance, (int, float)):
            lines.append(f"- {name} ({category}, ~{distance:.1f} km away)")
        else:
            lines.append(f"- {name} ({category})")
    return "\n".join(lines)


def build_cap_advisory_prompt(
    *,
    disaster_type: str | None,
    severity: str,
    district: str,
    state: str | None = None,
    shelters: list[dict[str, Any]] | None = None,
    incident: dict[str, Any] | None = None,
) -> str:
    """Build the prompt asking the model for a CAP-style advisory draft.

    Args:
        disaster_type: Hazard / disaster type driving the advisory.
        severity: Severity value (one of Critical/High/Medium/Low).
        district: The affected district (required).
        state: Optional affected state.
        shelters: Optional list of nearby shelter POIs.
        incident: Optional raw incident context for extra grounding.

    Returns:
        A plain-text prompt instructing the model to return a JSON object with
        ``title``, ``category``, ``severity``, ``target_scope`` and ``body``.
        All classification/wording decisions are the model's; no numbers are
        requested.
    """
    incident_title = ""
    if incident:
        incident_title = (
            incident.get("title") or incident.get("name") or ""
        )

    return (
        "You are an emergency public-information officer drafting a CAP-style "
        "(Common Alerting Protocol) public advisory for a disaster-response "
        "operations centre. Write a concise, calm, actionable advisory for the "
        "general public.\n\n"
        "Return a JSON object with EXACTLY these fields:\n"
        '  - "title": a short headline, 1 to 120 characters.\n'
        '  - "category": one of "Emergency Alert", "Evacuation Order", '
        '"Safety Announcement".\n'
        '  - "severity": one of "Critical", "High", "Medium", "Low".\n'
        '  - "target_scope": one of "State", "District", "Radius".\n'
        '  - "body": the advisory body text, 1 to 2000 characters, with clear '
        "guidance on what the public should do.\n\n"
        "Do NOT invent numeric figures (casualty counts, distances, times). "
        "Focus on clear safety guidance and direction to shelters when "
        "provided.\n\n"
        f"Disaster type: {disaster_type or 'Unspecified hazard'}\n"
        f"Severity: {severity}\n"
        f"Affected district: {district}\n"
        f"Affected state: {state or 'Unspecified'}\n"
        f"Incident reference: {incident_title or 'N/A'}\n"
        f"Nearby shelters:\n{_shelter_summary(shelters)}\n"
    )


__all__ = ["build_cap_advisory_prompt"]
