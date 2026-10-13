"""AI Emergency Call agent graph assembly (Req 7, 8.1).

``build_call_graph()`` wires the per-turn call nodes into a strictly linear
LangGraph ``StateGraph`` over :class:`~agent.state.call_state.CallState` and
returns the compiled graph.

Per-turn node order (Req 7.1-7.4)
=================================
``receive_utterance`` -> ``generate_guidance`` -> ``extract_details`` -> END

The per-turn graph deliberately contains only the three nodes that run on every
caller utterance. ``handover`` (Req 7.6, 7.7) and ``end_session`` (Req 7.5) are
lifecycle steps triggered by explicit caller actions (requesting a human, or the
call ending), so they are invoked directly by the agent entry point
(``agent.agents.call_agent``) rather than wired into the per-turn chain. This
keeps each turn's reasoning path small and fast (Req 7.1) and avoids running the
handover/summary logic on every utterance.

LangGraph API shape (mirrors ``agent/graphs/risk_graph.py``)
============================================================
* ``StateGraph(CallState)`` — construct over the TypedDict state schema.
* ``graph.add_node(name, fn)`` — ``fn`` takes and returns the state.
* ``graph.add_edge(START, first)`` / ``graph.add_edge(last, END)`` — entry/exit.
* ``graph.compile(checkpointer=...)`` — returns the runnable compiled graph,
  checkpointed with the shared saver from
  :func:`agent.memory.checkpointer.get_checkpointer`.
"""

from __future__ import annotations

from typing import Any

from langgraph.graph import END, START, StateGraph

from agent.memory.checkpointer import get_checkpointer
from agent.nodes.call import (
    extract_details,
    generate_guidance,
    receive_utterance,
)
from agent.state.call_state import CallState

# Node names (also used as the graph edge keys).
_RECEIVE = "receive_utterance"
_GUIDANCE = "generate_guidance"
_EXTRACT = "extract_details"


def build_call_graph() -> Any:
    """Build and compile the per-turn emergency-call graph.

    Returns:
        The compiled LangGraph graph, checkpointed with the shared saver, ready
        to ``invoke`` with an initial :class:`CallState`.
    """
    graph: StateGraph = StateGraph(CallState)

    graph.add_node(_RECEIVE, receive_utterance)
    graph.add_node(_GUIDANCE, generate_guidance)
    graph.add_node(_EXTRACT, extract_details)

    # Strictly linear per-turn wiring: START -> receive -> guidance -> extract.
    graph.add_edge(START, _RECEIVE)
    graph.add_edge(_RECEIVE, _GUIDANCE)
    graph.add_edge(_GUIDANCE, _EXTRACT)
    graph.add_edge(_EXTRACT, END)

    return graph.compile(checkpointer=get_checkpointer())


__all__ = ["build_call_graph"]
