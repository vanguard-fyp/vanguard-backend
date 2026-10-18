"""Full-response supervisor workflow (Req 8.2, 8.3).

``agent/workflows/full_response.py`` defines a **thin supervisor** LangGraph
``StateGraph`` for the canonical multi-agent flow that runs when an incident
becomes **Verified**:

```
Verified incident
    -> Risk Assessment
        -> Rescue Coordination        (always)
        -> Resource Management         (optional — only when a resource need is flagged)
        -> Public Communication draft  (optional — only when an advisory is warranted)
    -> HIL review boundary (STOP — the supervisor never publishes/dispatches)
```

Routing only (Req 8.3)
======================
The supervisor **routes and aggregates** — nothing else. It performs no
classification, scoring, extraction, distance/capacity math, or drafting
itself; every one of those lives inside the individual agent graphs. Each node
here is a thin shim that delegates to an existing agent entry function:

* ``assess_risk_node``      -> :func:`agent.agents.risk_agent.run_risk_assessment`
* ``recommend_rescue_node`` -> :func:`agent.agents.rescue_agent.run_rescue`
* ``recommend_resource_node`` -> :func:`agent.agents.resource_agent.run_resource_allocation`
* ``draft_advisory_node``   -> :func:`agent.agents.communication_agent.run_advisory_draft`
* ``hil_review_node``       -> no-op boundary marker; the graph ENDS here.

The two optional branches are selected by a code-only predicate that reads
flags already present on the incident (``needs_resources`` / ``needs_advisory``
and a few common aliases). Deciding *whether* to route is a sequencing
decision, not low-level reasoning — the branch targets, when taken, delegate
entirely to the agent graphs.

Graph shape
===========
``assess_risk`` fans out through a conditional edge to the selected downstream
nodes; each downstream node then flows into ``hil_review``, which is the single
convergence point wired to ``END``. The supervisor calls no publish/dispatch
side effect (those are HIL-gated and handled outside this workflow).

Offline / no-DB behaviour
=========================
This module is importable and runnable without a network connection or API
key: the delegated entry functions lazily load the LLM and skip persistence
when the incident carries no id, and the tool layer returns safe defaults
(e.g. ``get_teams`` -> ``[]``) on any read failure.
"""

from __future__ import annotations

import uuid
from typing import Any

from langgraph.graph import END, START, StateGraph

from agent.agents.communication_agent import run_advisory_draft
from agent.agents.rescue_agent import run_rescue
from agent.agents.resource_agent import run_resource_allocation
from agent.agents.risk_agent import run_risk_assessment
from app.core.logger import logger
from agent.memory.checkpointer import get_checkpointer
from agent.models.schemas import (
    AdvisoryDraftResult,
    RescueRecommendationResult,
    ResourceAllocationResult,
    RiskAssessmentResult,
)
from agent.state.common_state import CommonState

# The seven scoring inputs the Risk Assessment Agent consumes. The supervisor
# only *forwards* whichever of these the incident carries; it does no scoring
# itself (the risk graph defaults any missing/out-of-range input).
_SCORING_INPUT_KEYS: tuple[str, ...] = (
    "severity",
    "urgency",
    "affected_population",
    "accessibility_score",
    "infrastructure_damage",
    "weather_condition",
    "casualties_count",
)

# Flags (and common aliases) that indicate an optional branch should run. These
# are read as-is from the incident — the supervisor never derives them.
_RESOURCE_NEED_KEYS: tuple[str, ...] = (
    "needs_resources",
    "resource_needed",
    "requires_resources",
)
_ADVISORY_NEED_KEYS: tuple[str, ...] = (
    "needs_advisory",
    "advisory_needed",
    "requires_advisory",
    "public_warning",
)

# Node names (also used as the graph edge keys).
_ASSESS_RISK = "assess_risk"
_RECOMMEND_RESCUE = "recommend_rescue"
_RECOMMEND_RESOURCE = "recommend_resource"
_DRAFT_ADVISORY = "draft_advisory"
_HIL_REVIEW = "hil_review"


class FullResponseState(CommonState, total=False):
    """Supervisor state carrying the incident and each delegated result.

    Extends :class:`~agent.state.common_state.CommonState`. ``total=False`` so
    partial state is valid as nodes fill results progressively. The agent
    results are stored as their validated Pydantic models and dumped to dicts
    only at the aggregation boundary in :func:`run_full_response`.
    """

    incident: dict[str, Any]
    # Routing flags for the two optional branches (code-decided, not reasoned).
    route_resource: bool
    route_advisory: bool
    # Delegated agent results.
    risk: RiskAssessmentResult
    rescue: RescueRecommendationResult
    resource: ResourceAllocationResult
    advisory: AdvisoryDraftResult


def _truthy_flag(incident: dict[str, Any], keys: tuple[str, ...]) -> bool:
    """Return ``True`` iff any of ``keys`` is set to a truthy value on ``incident``.

    Pure predicate over flags already present on the incident — no reasoning.
    """
    for key in keys:
        if bool(incident.get(key)):
            return True
    return False


def _scoring_inputs_from_incident(incident: dict[str, Any]) -> dict[str, Any]:
    """Project the incident onto the Risk Assessment Agent's scoring inputs.

    This is a mechanical field projection, not scoring: it forwards whichever
    of the seven scoring inputs the incident carries and lets the risk graph
    default the rest.
    """
    return {key: incident[key] for key in _SCORING_INPUT_KEYS if key in incident}


def assess_risk_node(state: FullResponseState) -> dict[str, Any]:
    """Delegate to the Risk Assessment Agent and record routing flags.

    Forwards the incident's scoring inputs to :func:`run_risk_assessment` and
    returns the validated result together with the two optional-branch flags
    (read from the incident) so the conditional edge can route the fan-out. No
    scoring is performed here (Req 8.3).

    Returns only the keys it produces (``risk``, ``route_resource``,
    ``route_advisory``) so downstream parallel branches never collide on shared
    channels.
    """
    incident = dict(state.get("incident") or {})
    thread_id = state.get("thread_id")
    incident_id = incident.get("id")

    risk = run_risk_assessment(
        _scoring_inputs_from_incident(incident),
        incident_id=str(incident_id) if incident_id is not None else None,
        thread_id=thread_id,
    )

    route_resource = _truthy_flag(incident, _RESOURCE_NEED_KEYS)
    route_advisory = _truthy_flag(incident, _ADVISORY_NEED_KEYS)
    logger.info(
        "full_response: risk assessed "
        f"(priority={risk.priority_score}, confidence={risk.confidence_score}); "
        f"route_resource={route_resource}, route_advisory={route_advisory}"
    )
    return {
        "risk": risk,
        "route_resource": route_resource,
        "route_advisory": route_advisory,
    }


def recommend_rescue_node(state: FullResponseState) -> dict[str, Any]:
    """Delegate to the Rescue Coordination Agent (always on this flow).

    Returns only ``{"rescue": ...}`` — a partial update — because this node may
    run concurrently with the optional resource/advisory branches.
    """
    incident = dict(state.get("incident") or {})
    return {"rescue": run_rescue(incident, thread_id=state.get("thread_id"))}


def recommend_resource_node(state: FullResponseState) -> dict[str, Any]:
    """Delegate to the Resource Management Agent (optional branch).

    Only reached when the incident flagged a resource need. Forwards the
    incident's resource request fields verbatim; the resource graph does the
    availability/shortage arithmetic. Returns only ``{"resource": ...}``.
    """
    incident = dict(state.get("incident") or {})
    request: dict[str, Any] = dict(incident.get("resource_request") or {})
    # Carry the incident id so the resource agent can associate the request.
    if "incident_id" not in request and incident.get("id") is not None:
        request["incident_id"] = incident["id"]
    return {
        "resource": run_resource_allocation(request, thread_id=state.get("thread_id"))
    }


def draft_advisory_node(state: FullResponseState) -> dict[str, Any]:
    """Delegate to the Public Communication Agent (optional branch).

    Only reached when the incident flagged that an advisory is warranted. This
    produces a draft marked for human review; it never publishes (Req 8.3).
    Returns only ``{"advisory": ...}``.
    """
    incident = dict(state.get("incident") or {})
    return {
        "advisory": run_advisory_draft(incident, thread_id=state.get("thread_id"))
    }


def hil_review_node(state: FullResponseState) -> dict[str, Any]:
    """HIL-review boundary marker (STOP).

    The supervisor ends here. It does not publish announcements, dispatch
    missions, or commit inventory — those side effects are HIL-gated and live
    outside this workflow (Req 8.3).
    """
    logger.info("full_response: reached HIL review boundary (no side effects)")
    return {}


def _route_after_risk(state: FullResponseState) -> list[str]:
    """Fan-out selector after risk assessment (routing only).

    Returns the list of downstream node names to run in parallel: rescue is
    always included; resource and advisory are included only when their
    incident flag was set.
    """
    targets = [_RECOMMEND_RESCUE]
    if state.get("route_resource"):
        targets.append(_RECOMMEND_RESOURCE)
    if state.get("route_advisory"):
        targets.append(_DRAFT_ADVISORY)
    return targets


def build_full_response_graph() -> Any:
    """Build and compile the full-response supervisor graph.

    Returns:
        The compiled LangGraph graph, checkpointed with the shared saver, ready
        to ``invoke`` with an initial :class:`FullResponseState`.
    """
    graph = StateGraph(FullResponseState)  # pyrefly: ignore[bad-specialization]  # TypedDict states are valid for LangGraph; checker limitation

    graph.add_node(_ASSESS_RISK, assess_risk_node)
    graph.add_node(_RECOMMEND_RESCUE, recommend_rescue_node)
    graph.add_node(_RECOMMEND_RESOURCE, recommend_resource_node)
    graph.add_node(_DRAFT_ADVISORY, draft_advisory_node)
    graph.add_node(_HIL_REVIEW, hil_review_node)

    # Entry: Verified incident -> Risk Assessment.
    graph.add_edge(START, _ASSESS_RISK)

    # Fan out from risk to rescue + optional resource/advisory via a conditional
    # edge whose selector returns the subset of branch nodes to run.
    graph.add_conditional_edges(
        _ASSESS_RISK,
        _route_after_risk,
        [_RECOMMEND_RESCUE, _RECOMMEND_RESOURCE, _DRAFT_ADVISORY],
    )

    # Every downstream branch converges at the HIL-review boundary.
    graph.add_edge(_RECOMMEND_RESCUE, _HIL_REVIEW)
    graph.add_edge(_RECOMMEND_RESOURCE, _HIL_REVIEW)
    graph.add_edge(_DRAFT_ADVISORY, _HIL_REVIEW)

    # STOP at HIL review — no publish/dispatch.
    graph.add_edge(_HIL_REVIEW, END)

    return graph.compile(checkpointer=get_checkpointer())


def _dump(result: Any) -> Any:
    """Dump a Pydantic result to a plain dict, leaving ``None`` untouched."""
    if result is None:
        return None
    if hasattr(result, "model_dump"):
        return result.model_dump(mode="json")
    return result


def run_full_response(
    incident: dict[str, Any],
    *,
    thread_id: str | None = None,
) -> dict[str, Any]:
    """Run the full-response supervisor workflow and aggregate the results.

    The supervisor sequences a Verified incident through Risk Assessment and
    then fans out to Rescue Coordination plus the optional Resource Management
    and Public Communication branches, stopping at the HIL-review boundary. It
    only routes and aggregates — no scoring, classification, extraction, or
    side effects (Req 8.2, 8.3).

    Args:
        incident: The Verified incident. May carry the seven risk scoring
            inputs, an ``id`` (enabling the sub-agents' persistence), a
            ``resource_request`` mapping, and optional branch flags
            (``needs_resources`` / ``needs_advisory`` and aliases). When no
            ``id`` is present the delegated agents skip all DB writes.
        thread_id: Optional checkpoint thread id, propagated to every delegated
            agent. A random id is generated by each agent when not supplied.

    Returns:
        A structured dict with keys ``risk``, ``rescue``, ``resource`` and
        ``advisory``. ``risk`` and ``rescue`` are always present; ``resource``
        and ``advisory`` are ``None`` when their optional branch did not run.
        Each value is the corresponding agent result dumped to a dict.
    """
    resolved_thread_id = thread_id or str(uuid.uuid4())

    initial: FullResponseState = {
        "thread_id": resolved_thread_id,
        "incident": dict(incident or {}),
    }

    graph = build_full_response_graph()
    final: dict[str, Any] = graph.invoke(
        initial, config={"configurable": {"thread_id": resolved_thread_id}}
    )

    return {
        "risk": _dump(final.get("risk")),
        "rescue": _dump(final.get("rescue")),
        "resource": _dump(final.get("resource")),
        "advisory": _dump(final.get("advisory")),
    }


__all__ = [
    "FullResponseState",
    "assess_risk_node",
    "recommend_rescue_node",
    "recommend_resource_node",
    "draft_advisory_node",
    "hil_review_node",
    "build_full_response_graph",
    "run_full_response",
]
