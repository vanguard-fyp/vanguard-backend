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

The graph is compiled once and **without** a checkpointer: an evacuation plan
is a short, stateless, linear run that is never resumed or inspected later, and
checkpointing it to Postgres cost a remote write of the whole state (every
candidate and route polyline) after each of the seven nodes.
"""

from __future__ import annotations

from typing import Any

from langgraph.graph import END, START, StateGraph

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


_compiled: Any = None


def build_evacuation_graph() -> Any:
    """Build (once) and return the compiled evacuation-route graph.

    Returns:
        The compiled LangGraph graph, ready to ``invoke`` with an initial
        :class:`EvacuationState`.
    """
    global _compiled
    if _compiled is not None:
        return _compiled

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

    _compiled = graph.compile()
    return _compiled


__all__ = ["build_evacuation_graph"]
