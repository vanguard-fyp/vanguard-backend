"""Risk Assessment agent graph assembly (Req 2.5).

``build_risk_graph()`` wires the five risk nodes into a strictly linear
LangGraph ``StateGraph`` over :class:`~agent.state.risk_state.RiskState` and
returns the compiled graph.

Node order (Req 2.5)
====================
``gather_inputs`` -> ``compute_priority`` -> ``compute_confidence`` ->
``project_impact`` -> ``persist``

The first four nodes are deterministic, pure-code scorers; ``persist`` records
the results with transactional intent (and no-ops when the state carries no
incident id).

LangGraph API shape (verified against langgraph 1.2.x)
======================================================
* ``StateGraph(RiskState)`` — construct over the TypedDict state schema.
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
from agent.nodes.risk import (
    compute_confidence,
    compute_priority,
    gather_inputs,
    persist,
    project_impact,
)
from agent.state.risk_state import RiskState

# Node names (also used as the graph edge keys).
_GATHER = "gather_inputs"
_PRIORITY = "compute_priority"
_CONFIDENCE = "compute_confidence"
_PROJECT = "project_impact"
_PERSIST = "persist"


def build_risk_graph() -> Any:
    """Build and compile the risk assessment graph.

    Returns:
        The compiled LangGraph graph, checkpointed with the shared saver, ready
        to ``invoke`` with an initial :class:`RiskState`.
    """
    graph = StateGraph(RiskState)  # pyrefly: ignore[bad-specialization]  # TypedDict states are valid for LangGraph; checker limitation

    graph.add_node(_GATHER, gather_inputs)
    graph.add_node(_PRIORITY, compute_priority)
    graph.add_node(_CONFIDENCE, compute_confidence)
    graph.add_node(_PROJECT, project_impact)
    graph.add_node(_PERSIST, persist)

    # Strictly linear wiring: START -> ... -> persist -> END.
    graph.add_edge(START, _GATHER)
    graph.add_edge(_GATHER, _PRIORITY)
    graph.add_edge(_PRIORITY, _CONFIDENCE)
    graph.add_edge(_CONFIDENCE, _PROJECT)
    graph.add_edge(_PROJECT, _PERSIST)
    graph.add_edge(_PERSIST, END)

    return graph.compile(checkpointer=get_checkpointer())


__all__ = ["build_risk_graph"]
