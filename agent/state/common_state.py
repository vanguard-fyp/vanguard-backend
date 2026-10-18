"""Common state shared across all agent contexts (Req 10.2).

``total=False`` is used so that partial state is valid during graph
execution, since fields are filled progressively by the nodes.
"""

from typing import Any, TypedDict


class CommonState(TypedDict, total=False):
    """Fields shared by every per-context agent state."""

    thread_id: str
    user_id: str | None
    user_role: str | None  # RBAC role for the authority gate
    model_used: str
    errors: list[str]
    log_events: list[dict[str, Any]]
