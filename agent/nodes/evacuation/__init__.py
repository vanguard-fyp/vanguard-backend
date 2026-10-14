"""AI Evacuation Route agent nodes (Req 6).

Node order: ``validate_origin`` → ``select_candidates`` → ``rank_options`` → ``route`` →
``compute_metrics`` → ``assess_safety`` → ``persist``. Each downstream node
no-ops when an upstream guard has set a structured error / no-route flag on the
state.
"""

from agent.nodes.evacuation.assess_safety import assess_safety
from agent.nodes.evacuation.compute_metrics import compute_metrics
from agent.nodes.evacuation.persist import persist
from agent.nodes.evacuation.rank_options import rank_options
from agent.nodes.evacuation.route import route
from agent.nodes.evacuation.select_candidates import select_candidates
from agent.nodes.evacuation.validate_origin import validate_origin

__all__ = [
    "validate_origin",
    "select_candidates",
    "rank_options",
    "route",
    "compute_metrics",
    "assess_safety",
    "persist",
]
