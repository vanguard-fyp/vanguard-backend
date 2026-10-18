"""Risk Assessment Agent entry point (Req 2.6, 12.2).

``run_risk_assessment`` is the public, synchronous entry function for the
deterministic risk / priority scorer. It builds a fresh :class:`RiskState` from
the caller's scoring inputs, invokes the compiled risk graph (checkpointed), and
maps the final graph state onto a validated
:class:`~agent.models.schemas.RiskAssessmentResult`.

When ``incident_id`` is ``None`` the ``persist`` node performs no database writes
(see :mod:`agent.nodes.risk.persist`), so the agent can be run standalone — e.g.
during incident intake, from tests, or for ad-hoc scoring — without touching
Supabase. In that case ``persistence_failed`` is always ``False``.
"""

from __future__ import annotations

import uuid
from typing import Any

from agent.graphs.risk_graph import build_risk_graph
from agent.models.schemas import RiskAssessmentResult
from agent.state.risk_state import RiskState


def _coerce_int(value: Any, default: int = 0) -> int:
    """Coerce ``value`` to a non-negative int, falling back to ``default``."""
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return default


def _clamp_score(value: Any) -> int:
    """Coerce ``value`` to an int clamped into ``[0, 100]`` (default 0)."""
    return min(100, max(0, _coerce_int(value, 0)))


def run_risk_assessment(
    scoring_inputs: dict[str, Any],
    *,
    incident_id: str | None = None,
    thread_id: str | None = None,
) -> RiskAssessmentResult:
    """Run the deterministic risk assessment and return a validated result.

    Args:
        scoring_inputs: The seven scoring inputs (plus any optional context such
            as ``district``/``hazard``). Values that are missing or out of range
            are defaulted by the ``gather_inputs`` node, which records each
            substitution.
        incident_id: Optional id of the backing incident. When provided, the
            ``persist`` node writes an impact snapshot and updates the incident's
            ``ai_priority_score`` with transactional intent. When ``None``, no
            database writes occur.
        thread_id: Optional checkpoint thread id. A random id is generated when
            not supplied (the risk flow is stateless across runs, but the
            checkpointer requires a thread id).

    Returns:
        A validated :class:`RiskAssessmentResult` with ``priority_score``,
        ``confidence_score``, ``projected_affected_population``,
        ``substitutions`` and ``persistence_failed``.
    """
    inputs: dict[str, Any] = dict(scoring_inputs or {})
    if incident_id is not None:
        inputs["incident_id"] = incident_id

    resolved_thread_id = thread_id or str(uuid.uuid4())

    initial: RiskState = {
        "thread_id": resolved_thread_id,
        "scoring_inputs": inputs,
        "substitutions": [],
    }

    graph = build_risk_graph()
    final: dict[str, Any] = graph.invoke(
        initial, config={"configurable": {"thread_id": resolved_thread_id}}
    )

    return RiskAssessmentResult(
        priority_score=_clamp_score(final.get("priority_score")),
        confidence_score=_clamp_score(final.get("confidence_score")),
        projected_affected_population=_coerce_int(final.get("projection"), 0),
        substitutions=list(final.get("substitutions") or []),
        persistence_failed=bool(final.get("persistence_failed", False)),
        factors=list(final.get("priority_factors") or []),
    )


__all__ = ["run_risk_assessment"]
