"""Rescue node 8: ``draft_mission`` (LLM for text only; math in code).

Drafts the human-readable mission **title** and **objective** for the
recommended team / incident pair using the LLM (reasoning text only, Req 13.3),
and computes the ``recommended_personnel`` deterministically **in code**
(Req 3.6) — the LLM never produces numbers.

``recommended_personnel`` (deterministic, Req 3.6)
==================================================
The value is an integer clamped to ``[1, personnel_count]`` where
``personnel_count`` is the recommended team's roster size:

1. Start from the incident's expressed personnel need (``required_personnel`` /
   ``personnel_needed``), or the team's ``capacity_shortfall + available_capacity``
   when the need was annotated upstream by ``check_capacity``; default need is
   ``1`` when nothing is known.
2. Clamp into ``[1, personnel_count]``. A team always has at least one person
   available (it would not be ``Available`` otherwise), so the lower bound is
   ``1``; we never recommend more than the team actually has.

Because this is pure arithmetic over integers, identical inputs always yield the
same ``recommended_personnel``.

LLM resilience (Req 13.1)
=========================
The LLM is imported lazily inside the node so the module imports without a
Gemini API key (keeping the graph importable and testable offline). On any LLM
failure a deterministic fallback title/objective is used so the pipeline always
produces a mission draft and never raises into the graph.
"""

from __future__ import annotations

from typing import Any

from app.core.logger import logger
from agent.state.rescue_state import RescueState


def _non_negative_int(value: Any, default: int = 0) -> int:
    """Coerce ``value`` to a non-negative int, else ``default``."""
    if isinstance(value, bool):
        return default
    if isinstance(value, int):
        return value if value >= 0 else default
    if isinstance(value, float):
        return int(value) if value >= 0 and value == int(value) else default
    if isinstance(value, str):
        try:
            parsed = int(value.strip())
        except (ValueError, TypeError):
            return default
        return parsed if parsed >= 0 else default
    return default


def _compute_recommended_personnel(
    incident: dict[str, Any], team: dict[str, Any]
) -> int:
    """Compute an int personnel recommendation clamped to ``[1, personnel_count]``.

    Pure code (Req 3.6). The LLM is never consulted for this number.
    """
    personnel_count = _non_negative_int(
        team.get("available_personnel", team.get("personnel_count")), default=0
    )
    # A recommendable team has at least one person; guard the upper bound at 1.
    upper = max(1, personnel_count)

    # Determine the incident's personnel need. ``check_capacity`` may have
    # annotated the team with the required need (capacity_met covers it, else
    # available_capacity + capacity_shortfall reconstructs it).
    need = incident.get("required_personnel", incident.get("personnel_needed"))
    if need is None:
        available = _non_negative_int(team.get("available_capacity"), default=0)
        shortfall = _non_negative_int(team.get("capacity_shortfall"), default=0)
        reconstructed = available + shortfall
        need_int = reconstructed if reconstructed > 0 else 1
    else:
        need_int = _non_negative_int(need, default=1)

    # Clamp into [1, upper].
    return max(1, min(need_int if need_int >= 1 else 1, upper))


def _fallback_text(incident: dict[str, Any], team: dict[str, Any]) -> tuple[str, str]:
    """Deterministic title/objective used when the LLM is unavailable."""
    incident_title = (
        incident.get("title") or incident.get("name") or "emergency incident"
    )
    location = (
        incident.get("district")
        or incident.get("location")
        or incident.get("state")
        or "the affected area"
    )
    team_name = team.get("name") or team.get("team_name") or "the assigned team"
    title = f"Rescue response for {incident_title}"
    objective = (
        f"Deploy {team_name} to {location} to carry out rescue operations for "
        f"the reported {incident_title} and support affected people."
    )
    return title, objective


def _parse_title_objective(text: str) -> tuple[str, str]:
    """Best-effort split of free-form model text into (title, objective)."""
    cleaned = (text or "").strip()
    if not cleaned:
        return "", ""

    title = ""
    objective = ""
    for raw_line in cleaned.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        lowered = line.lower()
        if lowered.startswith("title"):
            title = line.split(":", 1)[-1].strip() if ":" in line else line
        elif lowered.startswith("objective"):
            objective = line.split(":", 1)[-1].strip() if ":" in line else line

    if title and objective:
        return title, objective

    # No explicit labels: first non-empty line is the title, the rest the body.
    lines = [ln.strip() for ln in cleaned.splitlines() if ln.strip()]
    if not lines:
        return "", ""
    if len(lines) == 1:
        return lines[0], lines[0]
    return lines[0], " ".join(lines[1:])


def draft_mission(state: RescueState) -> RescueState:
    """Draft mission title/objective (LLM) and personnel (code) for the pick.

    No-ops when there is no recommended team (e.g. empty ranking or an upstream
    coordinate error) — nothing to draft. Never raises into the graph.

    Args:
        state: Rescue state carrying ``recommended_team`` and ``incident``.

    Returns:
        The same ``state`` with ``mission_title``, ``mission_objective`` and the
        integer ``recommended_personnel`` set when a team was recommended.
    """
    team = state.get("recommended_team")
    if not team:
        # No recommendation to draft against (handled by recommend_team / the
        # coordinate-error path). Leave personnel unset.
        return state

    incident = state.get("incident") or {}

    # --- Deterministic: recommended_personnel in [1, personnel_count] -------
    recommended_personnel = _compute_recommended_personnel(incident, team)
    state["recommended_personnel"] = recommended_personnel

    # --- LLM (reasoning text only) with deterministic fallback --------------
    title: str
    objective: str
    try:
        # Lazy import so this module imports without a Gemini key / network.
        from agent.models.llm import generate_text
        from agent.prompts.rescue.draft_mission import build_draft_mission_prompt

        prompt = build_draft_mission_prompt(incident, team)
        text = generate_text(prompt)
        parsed_title, parsed_objective = _parse_title_objective(text)
        if parsed_title and parsed_objective:
            title, objective = parsed_title, parsed_objective
        else:
            logger.warning(
                "rescue.draft_mission: LLM returned unusable text; using fallback."
            )
            title, objective = _fallback_text(incident, team)
    except Exception as exc:  # noqa: BLE001 - degrade gracefully, never raise
        logger.warning(
            "rescue.draft_mission: LLM draft failed (%s); using deterministic "
            "fallback title/objective.",
            exc,
        )
        title, objective = _fallback_text(incident, team)

    state["mission_title"] = title
    state["mission_objective"] = objective
    return state


__all__ = ["draft_mission"]
