"""AI Emergency Call agent graph assembly (Req 7, 8.1).

``build_call_graph()`` wires the per-turn call nodes into a linear LangGraph
``StateGraph`` over :class:`~agent.state.call_state.CallState`.

Per-turn node order (Req 7.1-7.4)
=================================
``receive_utterance`` -> ``understand_turn`` -> ``find_places`` -> ``record_reply`` -> END

* ``understand_turn`` - one structured LLM call: intent, place need, extracted
  ``{location, hazard_type}`` and the spoken reply.
* ``find_places`` - only for place requests: real nearby places (evacuation
  planner / places source) added to the reply; a no-op otherwise.
* ``record_reply`` - appends the reply to the checkpointed transcript.

``handover`` (Req 7.6, 7.7) and ``end_session`` (Req 7.5) are lifecycle steps
triggered by explicit caller actions, so the agent entry point
(``agent.agents.call_agent``) invokes them directly.

The graph is compiled with the shared checkpointer, so a conversation survives a
backend restart when ``AGENT_CHECKPOINT_DSN`` is set.
"""

from __future__ import annotations

from typing import Any

from langgraph.graph import END, START, StateGraph

from agent.memory.checkpointer import get_checkpointer
from agent.nodes.call import find_places, receive_utterance, record_reply, understand_turn
from agent.state.call_state import CallState

_RECEIVE = "receive_utterance"
_UNDERSTAND = "understand_turn"
_PLACES = "find_places"
_RECORD = "record_reply"


def build_call_graph() -> Any:
    """Build and compile the per-turn emergency-call graph."""
    graph = StateGraph(CallState)  # pyrefly: ignore[bad-specialization]  # TypedDict states are valid for LangGraph; checker limitation

    graph.add_node(_RECEIVE, receive_utterance)
    graph.add_node(_UNDERSTAND, understand_turn)
    graph.add_node(_PLACES, find_places)
    graph.add_node(_RECORD, record_reply)

    graph.add_edge(START, _RECEIVE)
    graph.add_edge(_RECEIVE, _UNDERSTAND)
    graph.add_edge(_UNDERSTAND, _PLACES)
    graph.add_edge(_PLACES, _RECORD)
    graph.add_edge(_RECORD, END)

    return graph.compile(checkpointer=get_checkpointer())


__all__ = ["build_call_graph"]
