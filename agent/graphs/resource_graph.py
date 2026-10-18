"""Resource Management agent graph assembly (Req 4.1, 12.2).

``build_resource_graph()`` wires the seven resource nodes into a strictly linear
LangGraph ``StateGraph`` over :class:`~agent.state.resource_state.ResourceState`
and returns the compiled graph.

Node order (Req 4.1)
====================
``parse_request`` -> ``get_inventory`` -> ``get_allocations`` ->
``get_incident_priority`` -> ``compute_availability`` -> ``recommend`` ->
``build_recommendation``

Early abort
===========
There are no conditional edges: each node short-circuits internally when
``state['abort']`` is set (e.g. an invalid request in ``parse_request`` or a
missing inventory record in ``get_inventory``, Req 4.9). Downstream nodes then
pass the state through without producing a recommendation, so the
linear wiring is sufficient to realise the early-abort behaviour.

LangGraph API shape (mirrors :mod:`agent.graphs.risk_graph`)
============================================================
* ``StateGraph(ResourceState)`` — construct over the TypedDict state schema.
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
from agent.nodes.resource import (
    compute_availability,
    get_allocations,
    get_incident_priority,
    get_inventory,
    parse_request,
    build_recommendation,
    recommend,
)
from agent.state.resource_state import ResourceState

# Node names (also used as the graph edge keys).
_PARSE = "parse_request"
_INVENTORY = "get_inventory"
_ALLOCATIONS = "get_allocations"
_PRIORITY = "get_incident_priority"
_AVAILABILITY = "compute_availability"
_RECOMMEND = "recommend"
_BUILD_REC = "build_recommendation"


def build_resource_graph() -> Any:
    """Build and compile the resource allocation graph.

    Returns:
        The compiled LangGraph graph, checkpointed with the shared saver, ready
        to ``invoke`` with an initial :class:`ResourceState`.
    """
    graph = StateGraph(ResourceState)  # pyrefly: ignore[bad-specialization]  # TypedDict states are valid for LangGraph; checker limitation

    graph.add_node(_PARSE, parse_request)
    graph.add_node(_INVENTORY, get_inventory)
    graph.add_node(_ALLOCATIONS, get_allocations)
    graph.add_node(_PRIORITY, get_incident_priority)
    graph.add_node(_AVAILABILITY, compute_availability)
    graph.add_node(_RECOMMEND, recommend)
    graph.add_node(_BUILD_REC, build_recommendation)

    # Strictly linear wiring: START -> ... -> build_recommendation -> END.
    graph.add_edge(START, _PARSE)
    graph.add_edge(_PARSE, _INVENTORY)
    graph.add_edge(_INVENTORY, _ALLOCATIONS)
    graph.add_edge(_ALLOCATIONS, _PRIORITY)
    graph.add_edge(_PRIORITY, _AVAILABILITY)
    graph.add_edge(_AVAILABILITY, _RECOMMEND)
    graph.add_edge(_RECOMMEND, _BUILD_REC)
    graph.add_edge(_BUILD_REC, END)

    return graph.compile(checkpointer=get_checkpointer())


__all__ = ["build_resource_graph"]
