"""Resource tools: inventory, requests, teams (data owned by app services)."""

from agent.tools.resources.inventory import get_inventory, get_low_inventory
from agent.tools.resources.requests import get_pending_requests, get_requests
from agent.tools.resources.teams import get_deployable_teams, get_teams

__all__ = [
    "get_inventory",
    "get_low_inventory",
    "get_requests",
    "get_pending_requests",
    "get_teams",
    "get_deployable_teams",
]
