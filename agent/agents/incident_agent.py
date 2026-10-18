"""Incident Intelligence Agent entry points (Req 1.9, 1.10, 1.13, 12.2, 13.1).

Three public, synchronous entry functions:

* :func:`run_incident_intelligence` — runs the linear intake graph for a single
  raw report and maps the final state onto a validated
  :class:`~agent.models.schemas.IncidentIntelligenceResult`.
* :func:`run_scoped_insights` — pre-filters a list of incidents to the ones that
  qualify as Scoped_Insights **before any LLM call** (Req 1.13), using the
  pure-code ``scope_filter``.
* :func:`run_prediction_scan` — runs the rule-based ``predict_emerging`` path and
  persists any flagged AI-predicted incident.

The intake graph's ``persist`` node guards itself: a rejected / pending input,
or an unresolved ``disaster_type_id``, results in no database writes. That makes
``run_incident_intelligence`` safe to run offline on an invalid report — no
Supabase or Gemini access occurs.
"""

from __future__ import annotations

import uuid
from typing import Any, Literal

from agent.graphs.incident_graph import build_incident_graph
from agent.models.schemas import IncidentIntelligenceResult
from agent.nodes.incident.scope_filter import scope_filter
from agent.state.incident_state import IncidentState

__all__ = [
    "run_incident_intelligence",
    "run_scoped_insights",
    "run_prediction_scan",
]


def _as_uuid(value: Any) -> uuid.UUID | None:
    """Parse ``value`` into a ``UUID`` or return ``None`` if it is not one."""
    if value is None:
        return None
    if isinstance(value, uuid.UUID):
        return value
    try:
        return uuid.UUID(str(value).strip())
    except (ValueError, AttributeError, TypeError):
        return None


def _coerce_float(value: Any) -> float | None:
    """Coerce ``value`` to a float, or ``None`` if it is not numeric."""
    try:
        return float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None


_Severity = Literal["Critical", "High", "Medium", "Low"]
_SEVERITY_LABELS: tuple[_Severity, ...] = ("Critical", "High", "Medium", "Low")


def _normalise_severity(value: Any) -> _Severity | None:
    """Return a canonical severity label matching the schema, or ``None``."""
    if not isinstance(value, str):
        return None
    needle = value.strip().lower()
    for label in _SEVERITY_LABELS:
        if label.lower() == needle:
            return label
    return None


def _validation_error(final: dict[str, Any]) -> str | None:
    """Join recorded ``errors`` into a single validation-error string, or ``None``."""
    errors = [str(e).strip() for e in (final.get("errors") or []) if str(e).strip()]
    return "; ".join(errors) if errors else None


def run_incident_intelligence(
    raw_input: dict[str, Any],
    *,
    user: dict[str, Any] | None = None,
    thread_id: str | None = None,
) -> IncidentIntelligenceResult:
    """Run the incident intake graph and return a validated result (Req 1.15).

    Args:
        raw_input: The raw incident report payload (source, text/description,
            optional title / location / media / incident_id for updates).
        user: Optional acting user dict; its name is snapshotted into the audit
            log by the ``persist`` node (``"AI Agent"`` when absent).
        thread_id: Optional checkpoint thread id; a random one is generated when
            not supplied.

    Returns:
        A validated :class:`IncidentIntelligenceResult`. For a rejected or
        pending input, ``status`` reflects the rejection and ``validation_error``
        carries the reason(s); no database write occurs (persist guard skips).
    """
    resolved_thread_id = thread_id or str(uuid.uuid4())

    initial: IncidentState = {
        "thread_id": resolved_thread_id,
        "raw_input": dict(raw_input or {}),
        "errors": [],
    }
    if user is not None:
        initial["user"] = user

    graph = build_incident_graph()
    final: dict[str, Any] = graph.invoke(
        initial, config={"configurable": {"thread_id": resolved_thread_id}}
    )

    location = final.get("location")
    location = location if isinstance(location, dict) else {}

    return IncidentIntelligenceResult(
        disaster_type_id=_as_uuid(final.get("disaster_type_id")),
        state=location.get("state"),
        district=location.get("district"),
        lat=_coerce_float(location.get("lat")),
        lng=_coerce_float(location.get("lng")),
        severity=_normalise_severity(final.get("severity")),
        summary=str(final.get("summary") or ""),
        media_authenticity=_coerce_float(final.get("media_authenticity")),
        status=str(final.get("status") or "pending-review"),
        validation_error=_validation_error(final),
    )


def run_scoped_insights(
    incidents: list[dict[str, Any]],
    scope: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Pre-filter incidents to Scoped_Insights before any LLM call (Req 1.13).

    This is pure code: an incident is kept when it is active and at/above the
    critical severity threshold, or when it falls within the requested scope.
    Excluded incidents never reach the model.

    Args:
        incidents: Candidate incident dicts.
        scope: Optional requested scope (``lat``/``lng``/``radius_km`` and/or
            ``state``/``district``).

    Returns:
        The filtered list of qualifying incidents, in input order.
    """
    candidates = list(incidents) if isinstance(incidents, list) else []
    return scope_filter(candidates, scope if isinstance(scope, dict) else None)


def run_prediction_scan(
    context: dict[str, Any] | None = None,
    *,
    user: dict[str, Any] | None = None,
    thread_id: str | None = None,
) -> dict[str, Any] | None:
    """Run the emerging-hazard scan and persist results to ``hazard_predictions``.

    Predictions are no longer written into the factual ``incidents`` table; an
    officer promotes a prediction to an incident explicitly. ``context``,
    ``user`` and ``thread_id`` are accepted for signature compatibility.

    Returns the scan summary dict from
    :func:`app.services.intelligence.prediction_service.run_scan`.
    """
    from app.services.intelligence.prediction_service import run_scan

    return run_scan()
