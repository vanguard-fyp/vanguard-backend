"""Public Communication agent graph assembly (Req 5.1-5.3, 12.2).

``build_communication_graph()`` wires the advisory-drafting nodes into a
strictly linear LangGraph ``StateGraph`` over
:class:`~agent.state.communication_state.CommunicationState` and returns the
compiled graph.

Node order (Req 5.1-5.3)
========================
``validate_inputs`` -> ``draft_advisory`` -> ``mark_review``

``validate_inputs`` and ``mark_review`` are pure code; ``draft_advisory`` uses
the LLM for natural-language generation only.

``publish`` is deliberately **excluded** from the graph
=======================================================
Publishing an advisory is the single HIL-gated side effect of this agent
(writing an active ``announcements`` row, Req 5.4). The automatic graph only
ever produces a ``requires-human-review`` draft; the ``publish`` node is invoked
separately — and only after a human approves — so it never runs as part of
drafting. See :func:`agent.agents.communication_agent.publish_advisory`.

LangGraph API shape (mirrors ``agent/graphs/risk_graph.py``)
============================================================
* ``StateGraph(CommunicationState)`` — construct over the TypedDict state.
* ``graph.add_node(name, fn)`` — ``fn`` takes and returns the state.
* ``graph.add_edge(START, first)`` / ``graph.add_edge(last, END)`` — entry/exit.
* ``graph.compile(checkpointer=...)`` — returns the runnable compiled graph.
"""

from __future__ import annotations

from typing import Any

from langgraph.graph import END, START, StateGraph

from agent.memory.checkpointer import get_checkpointer
from agent.nodes.communication import (
    draft_advisory,
    mark_review,
    validate_inputs,
)
from agent.state.communication_state import CommunicationState

# Node names (also used as the graph edge keys).
_VALIDATE = "validate_inputs"
_DRAFT = "draft_advisory"
_REVIEW = "mark_review"


def build_communication_graph() -> Any:
    """Build and compile the public-communication draft graph.

    Returns:
        The compiled LangGraph graph, checkpointed with the shared saver, ready
        to ``invoke`` with an initial :class:`CommunicationState`. The graph
        produces a draft that always ends in a ``requires-human-review`` state;
        it never publishes (publishing is a separate HIL-gated step).
    """
    graph = StateGraph(CommunicationState)  # pyrefly: ignore[bad-specialization]  # TypedDict states are valid for LangGraph; checker limitation

    graph.add_node(_VALIDATE, validate_inputs)
    graph.add_node(_DRAFT, draft_advisory)
    graph.add_node(_REVIEW, mark_review)

    # Strictly linear wiring: START -> validate -> draft -> review -> END.
    graph.add_edge(START, _VALIDATE)
    graph.add_edge(_VALIDATE, _DRAFT)
    graph.add_edge(_DRAFT, _REVIEW)
    graph.add_edge(_REVIEW, END)

    return graph.compile(checkpointer=get_checkpointer())


__all__ = ["build_communication_graph"]
