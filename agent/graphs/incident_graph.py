"""Incident Intelligence agent graph assembly (Req 1.1, 1.9, 1.10).

``build_incident_graph()`` wires the eight incident intake nodes into a strictly
linear LangGraph ``StateGraph`` over
:class:`~agent.state.incident_state.IncidentState` and returns the compiled
graph.

Node order (Req 1.1)
====================
``collect`` -> ``validate`` -> ``classify_type`` -> ``extract_location`` ->
``score_priority`` -> ``media_authenticity`` -> ``summarise`` -> ``persist``

``collect``, ``validate``, ``score_priority`` are deterministic (no LLM).
``classify_type``, ``extract_location``, ``media_authenticity``, ``summarise``
reason with the LLM (imported lazily, resilient). ``persist`` writes the
``incidents`` row and the ``incident_logs`` audit entry, degrading gracefully and
never raising into the graph.

The prediction path (``predict_emerging``) and the scoped-insight pre-filter
(``scope_filter_node``) are **separate entry points** — not part of this linear
intake graph — and are driven directly by the agent module.

LangGraph API shape (mirrors ``agent/graphs/risk_graph.py``)
============================================================
* ``StateGraph(IncidentState)`` — construct over the TypedDict state schema.
* ``graph.add_node(name, fn)`` — ``fn`` takes and returns the state.
* ``graph.add_edge(START, first)`` / ``graph.add_edge(last, END)`` — entry/exit.
* ``graph.add_edge(a, b)`` — ordinary sequential edge.
* ``graph.compile(checkpointer=...)`` — returns the runnable compiled graph.

The compiled graph is checkpointed with the shared saver from
:func:`agent.memory.checkpointer.get_checkpointer`.
"""

from __future__ import annotations

from typing import Any

from langgraph.graph import END, START, StateGraph

from agent.memory.checkpointer import get_checkpointer
from agent.nodes.incident import (
    classify_type,
    collect,
    extract_location,
    media_authenticity,
    persist,
    score_priority,
    summarise,
    validate,
)
from agent.state.incident_state import IncidentState

# Node names (also used as the graph edge keys).
_COLLECT = "collect"
_VALIDATE = "validate"
_CLASSIFY = "classify_type"
_LOCATION = "extract_location"
_SCORE = "score_priority"
_MEDIA = "media_authenticity"
_SUMMARISE = "summarise"
_PERSIST = "persist"


def build_incident_graph() -> Any:
    """Build and compile the incident intake graph.

    Returns:
        The compiled LangGraph graph, checkpointed with the shared saver, ready
        to ``invoke`` with an initial :class:`IncidentState`.
    """
    graph = StateGraph(IncidentState)  # pyrefly: ignore[bad-specialization]  # TypedDict states are valid for LangGraph; checker limitation

    graph.add_node(_COLLECT, collect)
    graph.add_node(_VALIDATE, validate)
    graph.add_node(_CLASSIFY, classify_type)
    graph.add_node(_LOCATION, extract_location)
    graph.add_node(_SCORE, score_priority)
    graph.add_node(_MEDIA, media_authenticity)
    graph.add_node(_SUMMARISE, summarise)
    graph.add_node(_PERSIST, persist)

    # Strictly linear wiring: START -> collect -> ... -> persist -> END.
    graph.add_edge(START, _COLLECT)
    graph.add_edge(_COLLECT, _VALIDATE)
    graph.add_edge(_VALIDATE, _CLASSIFY)
    graph.add_edge(_CLASSIFY, _LOCATION)
    graph.add_edge(_LOCATION, _SCORE)
    graph.add_edge(_SCORE, _MEDIA)
    graph.add_edge(_MEDIA, _SUMMARISE)
    graph.add_edge(_SUMMARISE, _PERSIST)
    graph.add_edge(_PERSIST, END)

    return graph.compile(checkpointer=get_checkpointer())


__all__ = ["build_incident_graph"]
