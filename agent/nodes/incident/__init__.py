"""Incident Intelligence agent nodes.

Each node is a LangGraph-style callable ``def node(state: IncidentState) -> IncidentState``
and lives in its own module. They run in a strictly sequential pipeline (Req 1.1):

    collect -> validate -> classify_type -> extract_location
            -> score_priority -> media_authenticity -> summarise

LLM usage lives entirely behind ``agent/models/llm`` and is imported lazily
inside the reasoning nodes, so every module here is importable without a network
connection or API key. Deterministic work (``collect``, ``validate``,
``score_priority``) performs no LLM calls at all.
"""

from agent.nodes.incident.classify_type import classify_type
from agent.nodes.incident.collect import collect
from agent.nodes.incident.extract_location import extract_location
from agent.nodes.incident.media_authenticity import media_authenticity
from agent.nodes.incident.persist import persist
from agent.nodes.incident.predict_emerging import predict_emerging
from agent.nodes.incident.scope_filter import scope_filter, scope_filter_node
from agent.nodes.incident.score_priority import score_priority
from agent.nodes.incident.summarise import summarise
from agent.nodes.incident.validate import validate

__all__ = [
    "collect",
    "validate",
    "classify_type",
    "extract_location",
    "score_priority",
    "media_authenticity",
    "summarise",
    "persist",
    "predict_emerging",
    "scope_filter",
    "scope_filter_node",
]
