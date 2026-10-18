"""AI Evacuation Route agent graph assembly (Req 6.5, 12.2).

``build_evacuation_graph()`` wires the six evacuation nodes into a strictly
linear LangGraph ``StateGraph`` over
:class:`~agent.state.evacuation_state.EvacuationState` and returns the compiled
graph.

Node order (Req 6)
==================
``validate_origin`` -> ``select_candidates`` -> ``route`` ->
``compute_metrics`` -> ``assess_safety`` -> ``persist``

``validate_origin`` and ``route`` are the only two nodes that can short-circuit
the pipeline: on an invalid origin (Req 6.2) or when no reachable Operational
candidate exists (Req 6.8) they set a structured ``error`` and ``no_route`` so
every downstream node no-ops (see each node's ``_blocked`` guard) and
``persist`` writes nothing.

LangGraph API shape (mirrors ``agent/graphs/risk_graph.py``)
============================================================
* ``StateGraph(EvacuationState)`` — construct over the TypedDict state schema.
* ``graph.add_node(name, fn)`` — ``fn`` takes and returns the state.
* ``graph.add_edge(START, first)`` / ``graph.add_edge(last, END)`` — entry/exit
  using the ``START`` / ``END`` sentinels from ``langgraph.graph``.
* ``graph.add_edge(a, b)`` — ordinary sequential edge.
* ``graph.compile(checkpointer=...)`` — returns the runnable compiled graph.

The compiled graph is checkpointed with the shared saver from
:func:`agent.memory.checkpointer.get_checkpointer`.
"""

from __future__ import annotations

from typing import Any

from langgraph.graph import END, START, StateGraph

from agent.memory.checkpointer import get_checkpointer
from agent.nodes.evacuation import (
    assess_safety,
    compute_metrics,
    persist,
    rank_options,
    route,
    select_candidates,
    validate_origin,
)
from agent.state.evacuation_state import EvacuationState

# Node names (also used as the graph edge keys).
_VALIDATE = "validate_origin"
_SELECT = "select_candidates"
_RANK = "rank_options"
_ROUTE = "route"
_METRICS = "compute_metrics"
_SAFETY = "assess_safety"
_PERSIST = "persist"


def build_evacuation_graph() -> Any:
    """Build and compile the evacuation-route graph.

    Returns:
        The compiled LangGraph graph, checkpointed with the shared saver, ready
        to ``invoke`` with an initial :class:`EvacuationState`.
    """
    graph = StateGraph(EvacuationState)  # pyrefly: ignore[bad-specialization]  # TypedDict states are valid for LangGraph; checker limitation

    graph.add_node(_VALIDATE, validate_origin)
    graph.add_node(_SELECT, select_candidates)
    graph.add_node(_RANK, rank_options)
    graph.add_node(_ROUTE, route)
    graph.add_node(_METRICS, compute_metrics)
    graph.add_node(_SAFETY, assess_safety)
    graph.add_node(_PERSIST, persist)

    # Strictly linear wiring: START -> ... -> persist -> END.
    graph.add_edge(START, _VALIDATE)
    graph.add_edge(_VALIDATE, _SELECT)
    graph.add_edge(_SELECT, _RANK)
    graph.add_edge(_RANK, _ROUTE)
    graph.add_edge(_ROUTE, _METRICS)
    graph.add_edge(_METRICS, _SAFETY)
    graph.add_edge(_SAFETY, _PERSIST)
    graph.add_edge(_PERSIST, END)

    return graph.compile(checkpointer=get_checkpointer())


__all__ = ["build_evacuation_graph"]
