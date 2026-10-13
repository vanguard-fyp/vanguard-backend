"""Communication node 3: ``mark_review`` (code, Req 5.3).

Stamps the drafted advisory with a status indicating it requires human review
before it can be published. This is the explicit signal that the AI only
*recommends* — a human must approve the draft before any ``announcements`` row
is written (the publish step is separately HIL-gated, Req 5.4).

When no draft exists (insufficient inputs left ``draft`` as ``None`` in
``draft_advisory``), there is nothing to mark and the node is a no-op.
"""

from __future__ import annotations

from agent.state.communication_state import CommunicationState

# The status every freshly drafted advisory carries until a human approves it.
REQUIRES_REVIEW_STATUS = "requires-human-review"


def mark_review(state: CommunicationState) -> CommunicationState:
    """Set the draft status to ``requires-human-review`` (Req 5.3).

    Args:
        state: Communication state after ``draft_advisory``.

    Returns:
        The same ``state`` with ``draft['status']`` set when a draft exists;
        otherwise unchanged.
    """
    draft = state.get("draft")
    if not draft:
        # No draft to mark (insufficient inputs). Nothing to do.
        return state

    draft["status"] = REQUIRES_REVIEW_STATUS
    state["draft"] = draft
    return state


__all__ = ["mark_review", "REQUIRES_REVIEW_STATUS"]
