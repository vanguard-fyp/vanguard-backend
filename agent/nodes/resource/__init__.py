"""Resource Management agent nodes (deterministic quantity math, no LLM).

Each node is a LangGraph-style callable ``def node(state: ResourceState) -> ResourceState``
and lives in its own module. They run in order (Req 4.1):

    parse_request -> get_inventory -> get_allocations
        -> get_incident_priority -> compute_availability -> recommend -> build_recommendation

The quantity calculations are performed in application code rather than via the
LLM (Req 4.3, 4.7). A missing inventory record aborts the pipeline so no
recommendation is produced (Req 4.9). ``recommend`` uses the LLM only to draft
the rationale text; ``build_recommendation`` returns the advisory record (not
persisted) and never touches warehouse stock — committing stock is a HIL-gated
side effect (Req 4.5, 4.6).
"""

from agent.nodes.resource.compute_availability import compute_availability
from agent.nodes.resource.get_allocations import get_allocations
from agent.nodes.resource.get_incident_priority import get_incident_priority
from agent.nodes.resource.get_inventory import get_inventory
from agent.nodes.resource.parse_request import parse_request
from agent.nodes.resource.build_recommendation import build_recommendation
from agent.nodes.resource.recommend import recommend

__all__ = [
    "parse_request",
    "get_inventory",
    "get_allocations",
    "get_incident_priority",
    "compute_availability",
    "recommend",
    "build_recommendation",
]
