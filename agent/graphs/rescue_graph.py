"""Rescue Coordination agent graph assembly (Req 3).

``build_rescue_graph()`` wires the nine rescue nodes into a strictly linear
LangGraph ``StateGraph`` over :class:`~agent.state.rescue_state.RescueState` and
returns the compiled graph.

Node order
==========
``find_available`` -> ``filter_capability`` -> ``calc_distance`` ->
``check_accessibility`` -> ``check_capacity`` -> ``rank`` ->
``recommend_team`` -> ``draft_mission`` -> ``build_recommendation``

The first six nodes are deterministic filtering/ranking stages (task 10.1).
``recommend_team`` selects the top-ranked team (or flags "no suitable team"),
``draft_mission`` drafts the mission text via the LLM and computes personnel in
code, and ``build_recommendation`` returns the advisory record — nothing is
written and no mission is created or dispatched (that is HIL-gated).

LangGraph API shape (mirrors :mod:`agent.graphs.risk_graph`)
============================================================
* ``StateGraph(RescueState)`` — construct over the TypedDict state schema.
* ``graph.add_node(name, fn)`` — ``fn`` takes and returns the state.
* ``graph.add_edge(START, first)`` / ``graph.add_edge(last, END)`` — entry/exit.
* ``graph.add_edge(a, b)`` — ordinary sequential edge.
* ``graph.compile(checkpointer=...)`` — returns the runnable compiled graph.
"""

from __future__ import annotations

from typing import Any

from langgraph.graph import END, START, StateGraph

from agent.memory.checkpointer import get_checkpointer
from agent.nodes.rescue import (
    calc_distance,
    check_accessibility,
    check_capacity,
    draft_mission,
    filter_capability,
    find_available,
    build_recommendation,
    rank,
    recommend_team,
)
from agent.state.rescue_state import RescueState

# Node names (also used as the graph edge keys).
_FIND = "find_available"
_FILTER = "filter_capability"
_DISTANCE = "calc_distance"
_ACCESS = "check_accessibility"
_CAPACITY = "check_capacity"
_RANK = "rank"
_RECOMMEND = "recommend_team"
_DRAFT = "draft_mission"
_BUILD_REC = "build_recommendation"


def build_rescue_graph() -> Any:
    """Build and compile the rescue coordination graph.

    Returns:
        The compiled LangGraph graph, checkpointed with the shared saver, ready
        to ``invoke`` with an initial :class:`RescueState`.
    """
    graph = StateGraph(RescueState)  # pyrefly: ignore[bad-specialization]  # TypedDict states are valid for LangGraph; checker limitation

    graph.add_node(_FIND, find_available)
    graph.add_node(_FILTER, filter_capability)
    graph.add_node(_DISTANCE, calc_distance)
    graph.add_node(_ACCESS, check_accessibility)
    graph.add_node(_CAPACITY, check_capacity)
    graph.add_node(_RANK, rank)
    graph.add_node(_RECOMMEND, recommend_team)
    graph.add_node(_DRAFT, draft_mission)
    graph.add_node(_BUILD_REC, build_recommendation)

    # Strictly linear wiring: START -> ... -> build_recommendation -> END.
    graph.add_edge(START, _FIND)
    graph.add_edge(_FIND, _FILTER)
    graph.add_edge(_FILTER, _DISTANCE)
    graph.add_edge(_DISTANCE, _ACCESS)
    graph.add_edge(_ACCESS, _CAPACITY)
    graph.add_edge(_CAPACITY, _RANK)
    graph.add_edge(_RANK, _RECOMMEND)
    graph.add_edge(_RECOMMEND, _DRAFT)
    graph.add_edge(_DRAFT, _BUILD_REC)
    graph.add_edge(_BUILD_REC, END)

    return graph.compile(checkpointer=get_checkpointer())


__all__ = ["build_rescue_graph"]
