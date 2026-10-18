"""Rescue Coordination Agent entry point (Req 3, 12.2).

``run_rescue`` is the public, synchronous entry function for the rescue-team
recommendation agent. It builds a fresh :class:`RescueState` from the caller's
incident, invokes the compiled rescue graph (checkpointed), and maps the final
graph state onto a validated
:class:`~agent.models.schemas.RescueRecommendationResult`.

Result mapping
==============
- ``recommended_team_id`` / ``recommended_personnel`` — the picked team and the
  code-computed personnel (``None`` when no team was suitable).
- ``ranked_teams`` — the ranked candidates mapped to
  :class:`~agent.models.schemas.RankedTeam` (id, composite score, distance).
- ``excluded`` — teams dropped during filtering mapped to
  :class:`~agent.models.schemas.ExclusionReason`.
- ``recommendation`` — the validated ``AdvisoryRecommendation`` built by the
  ``build_recommendation`` node (``None`` when nothing was recommended).
- ``error`` — set on the coordinate-error path (invalid incident coordinates,
  Req 3.7) or the "no suitable team" path (Req 3.12). When ``error`` is set no
  recommendation is returned.

Offline / no-DB behaviour
=========================
The agent writes nothing to the database; the persisted rescue advice is the
assessment's ``rescue_recommendation`` block, written by the intelligence
pipeline. The ``find_available`` node reads teams through the
tool layer, which returns ``[]`` on any read failure.
"""

from __future__ import annotations

import uuid
from typing import Any

from agent.graphs.rescue_graph import build_rescue_graph
from agent.models.schemas import (
    AdvisoryRecommendation,
    ExclusionReason,
    RankedTeam,
    RescueRecommendationResult,
)
from agent.state.rescue_state import RescueState


def _as_uuid(value: Any) -> uuid.UUID | None:
    """Return a :class:`uuid.UUID` for ``value``, or ``None`` if not parseable."""
    if value is None:
        return None
    if isinstance(value, uuid.UUID):
        return value
    try:
        return uuid.UUID(str(value))
    except (ValueError, AttributeError, TypeError):
        return None


def _map_ranked(ranked: list[dict[str, Any]]) -> list[RankedTeam]:
    """Map ranked candidate dicts to validated ``RankedTeam`` entries.

    Candidates whose id is not a valid UUID are skipped (the schema requires a
    UUID ``team_id``); the deterministic ordering of the remainder is preserved.
    """
    out: list[RankedTeam] = []
    for team in ranked:
        team_id = _as_uuid(team.get("id"))
        if team_id is None:
            continue
        out.append(
            RankedTeam(
                team_id=team_id,
                score=float(team.get("composite_score", 0.0) or 0.0),
                distance_km=float(team.get("distance_km", 0.0) or 0.0),
            )
        )
    return out


def _map_excluded(excluded: list[dict[str, Any]]) -> list[ExclusionReason]:
    """Map exclusion dicts to validated ``ExclusionReason`` entries.

    Entries without a valid UUID team id are skipped (the schema requires one).
    """
    out: list[ExclusionReason] = []
    for item in excluded:
        team_id = _as_uuid(item.get("team_id"))
        if team_id is None:
            continue
        out.append(
            ExclusionReason(team_id=team_id, reason=str(item.get("reason", "excluded")))
        )
    return out


def run_rescue(
    incident: dict[str, Any],
    *,
    thread_id: str | None = None,
) -> RescueRecommendationResult:
    """Run the rescue coordination pipeline and return a validated result.

    Args:
        incident: The incident to coordinate a rescue for. Expected to carry
            ``lat``/``lng`` (invalid/missing coordinates yield an error result
            with no recommendation, Req 3.7) and may carry ``id`` (enabling the
            recommendation DB write), ``severity``/``priority`` and a personnel
            need (``required_personnel`` / ``personnel_needed``).
        thread_id: Optional checkpoint thread id. A random id is generated when
            not supplied.

    Returns:
        A validated :class:`RescueRecommendationResult`.
    """
    resolved_thread_id = thread_id or str(uuid.uuid4())

    initial: RescueState = {
        "thread_id": resolved_thread_id,
        "incident": dict(incident or {}),
        "candidates": [],
        "excluded": [],
    }

    graph = build_rescue_graph()
    final: dict[str, Any] = graph.invoke(
        initial, config={"configurable": {"thread_id": resolved_thread_id}}
    )

    ranked_teams = _map_ranked(list(final.get("ranked") or []))
    excluded = _map_excluded(list(final.get("excluded") or []))

    # --- Error paths: no recommendation returned (Req 3.7, 3.12) ------------
    coordinate_error = final.get("coordinate_error")
    if coordinate_error:
        return RescueRecommendationResult(
            recommended_team_id=None,
            recommended_personnel=None,
            ranked_teams=ranked_teams,
            excluded=excluded,
            recommendation=None,
            error=str(coordinate_error),
        )

    if final.get("no_suitable_team"):
        return RescueRecommendationResult(
            recommended_team_id=None,
            recommended_personnel=None,
            ranked_teams=ranked_teams,
            excluded=excluded,
            recommendation=None,
            error="no suitable rescue team available",
        )

    # --- Success path -------------------------------------------------------
    recommended_team_id = _as_uuid(final.get("recommended_team_id"))
    recommendation = final.get("recommendation")
    if not isinstance(recommendation, AdvisoryRecommendation):
        recommendation = None

    personnel = final.get("recommended_personnel")
    recommended_personnel = (
        int(personnel) if isinstance(personnel, int) and personnel >= 1 else None
    )

    return RescueRecommendationResult(
        recommended_team_id=recommended_team_id,
        recommended_personnel=recommended_personnel,
        ranked_teams=ranked_teams,
        excluded=excluded,
        recommendation=recommendation,
        error=None,
    )


__all__ = ["run_rescue"]
