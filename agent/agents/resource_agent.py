"""Resource Management Agent entry point (Req 4.8, 12.2).

``run_resource_allocation`` is the public, synchronous entry function for the
resource allocation pipeline. It builds a fresh
:class:`~agent.state.resource_state.ResourceState` from the caller's request,
invokes the compiled resource graph (checkpointed), and maps the final graph
state onto a validated
:class:`~agent.models.schemas.ResourceAllocationResult`.

Quantities are computed deterministically in the ``recommend`` node (Req 4.7)
and the advisory record is built by the ``build_recommendation`` node (Req 4.4);
it is returned, not persisted. The agent never commits warehouse stock — that is a HIL-gated
side effect handled elsewhere (Req 4.5, 4.6).

Abort handling (Req 4.9)
========================
When the request is invalid or the inventory record is missing, the pipeline
aborts: no recommendation is produced, ``error`` is populated from the recorded
state errors, and ``availability_status`` falls back to a safe default
(``"Critical"``) because the output schema requires one of the three status
values.
"""

from __future__ import annotations

import uuid
from typing import Any

from agent.graphs.resource_graph import build_resource_graph
from agent.models.schemas import AdvisoryRecommendation, ResourceAllocationResult
from agent.state.resource_state import ResourceState

# Valid generated inventory statuses; anything else falls back to the safe
# default below so the output schema always validates.
_VALID_STATUSES = {"Critical", "Low Stock", "Sufficient"}
_SAFE_DEFAULT_STATUS = "Critical"


def _coerce_non_negative_int(value: Any, default: int = 0) -> int:
    """Coerce ``value`` to a non-negative int, falling back to ``default``."""
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return default


def _resolve_status(value: Any) -> str:
    """Return a valid availability status, or the safe default."""
    if isinstance(value, str) and value in _VALID_STATUSES:
        return value
    return _SAFE_DEFAULT_STATUS


def _resolve_error(final: dict[str, Any]) -> str | None:
    """Join any recorded state errors into a single error string, or ``None``."""
    errors = final.get("errors") or []
    if not errors:
        return None
    return "; ".join(str(error) for error in errors)


def run_resource_allocation(
    request: dict[str, Any],
    *,
    thread_id: str | None = None,
) -> ResourceAllocationResult:
    """Run the resource allocation pipeline and return a validated result.

    Args:
        request: The resource request payload (``resource_type_id``,
            ``quantity_requested``, ``urgency``, optional ``incident_id``).
        thread_id: Optional checkpoint thread id. A random id is generated when
            not supplied (the resource flow is stateless across runs, but the
            checkpointer requires a thread id).

    Returns:
        A validated :class:`ResourceAllocationResult` with ``recommended_qty``,
        ``availability_status``, ``shortage_qty``, an optional advisory
        ``recommendation`` record, and an optional ``error`` (set when the
        pipeline aborts, e.g. a missing inventory record, Req 4.9).
    """
    resolved_thread_id = thread_id or str(uuid.uuid4())

    initial: ResourceState = {
        "thread_id": resolved_thread_id,
        "request": dict(request or {}),
        "errors": [],
    }

    graph = build_resource_graph()
    final: dict[str, Any] = graph.invoke(
        initial, config={"configurable": {"thread_id": resolved_thread_id}}
    )

    error = _resolve_error(final)
    aborted = bool(final.get("abort"))

    recommended_qty = _coerce_non_negative_int(final.get("recommended_qty"), 0)
    shortage_qty = _coerce_non_negative_int(final.get("shortage_qty"), 0)
    availability_status = _resolve_status(final.get("availability_status"))

    recommendation_payload = final.get("recommendation")
    recommendation: AdvisoryRecommendation | None = None
    if isinstance(recommendation_payload, dict):
        recommendation = AdvisoryRecommendation.model_validate(recommendation_payload)

    return ResourceAllocationResult(
        recommended_qty=0 if aborted else recommended_qty,
        availability_status=availability_status,  # type: ignore[arg-type]
        shortage_qty=0 if aborted else shortage_qty,
        recommendation=recommendation,
        error=error,
    )


__all__ = ["run_resource_allocation"]
