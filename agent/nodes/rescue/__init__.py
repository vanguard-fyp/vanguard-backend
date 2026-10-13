"""Rescue Coordination agent nodes.

Deterministic (no-LLM) nodes for the rescue-team ranking pipeline, in order:

1. :func:`find_available`    — candidate teams with status ``Available`` (Req 3.2)
2. :func:`filter_capability` — capability/specialization match (Req 3.1)
3. :func:`calc_distance`     — Haversine km; coord validity + incident error (Req 3.3, 3.7)
4. :func:`check_accessibility` — road accessibility; undeterminable → exclude (Req 3.8)
5. :func:`check_capacity`    — personnel capacity vs incident need
6. :func:`rank`              — strict total order with documented tie-breaks (Req 3.4, 3.5)
7. :func:`recommend_team`    — pick top / "no suitable team" marker (Req 3.11, 3.12)
8. :func:`draft_mission`     — LLM title/objective + code personnel (Req 3.6, 13.3)
9. :func:`build_recommendation` — advisory record, no DB write, no dispatch (Req 3.10, 3.13)
"""

from agent.nodes.rescue.calc_distance import calc_distance
from agent.nodes.rescue.check_accessibility import check_accessibility
from agent.nodes.rescue.check_capacity import check_capacity
from agent.nodes.rescue.draft_mission import draft_mission
from agent.nodes.rescue.filter_capability import filter_capability
from agent.nodes.rescue.find_available import find_available
from agent.nodes.rescue.build_recommendation import build_recommendation
from agent.nodes.rescue.rank import rank
from agent.nodes.rescue.recommend_team import recommend_team

__all__ = [
    "find_available",
    "filter_capability",
    "calc_distance",
    "check_accessibility",
    "check_capacity",
    "rank",
    "recommend_team",
    "draft_mission",
    "build_recommendation",
]
