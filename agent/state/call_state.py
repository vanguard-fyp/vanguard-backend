"""Voice-call agent state (Req 10).

Fields are filled progressively by the per-turn call nodes
(``receive_utterance`` -> ``generate_guidance`` -> ``extract_details``) plus the
explicitly-invoked ``handover`` and ``end_session`` steps. ``total=False`` keeps
partial state valid during graph execution.
"""

from agent.state.common_state import CommonState


class CallState(CommonState, total=False):
    """State for the AI voice-call / handover agent."""

    # --- Identity / guard inputs (Req 7.1) ---------------------------------
    room_id: str
    is_ai: bool
    room_status: str  # voice_rooms.status: active / completed / cancelled
    requester_id: str | None

    # --- Per-turn conversation (Req 7.1) -----------------------------------
    utterance: str  # the incoming caller utterance for this turn
    utterances: list[dict]  # running list of {"role", "content"} turns
    active: bool  # set by receive_utterance guard; False short-circuits the turn

    # --- Guidance (Req 7.1, 7.2) -------------------------------------------
    steps: list[str]  # <= 3 actionable guidance steps

    # --- Extraction (Req 7.3, 7.4) -----------------------------------------
    extracted: dict  # {location, hazard_type}, null-equivalent when absent

    # --- Handover (Req 7.6, 7.7) -------------------------------------------
    handover_requested: bool
    handover_signal: dict  # structured signal emitted to the human matching flow
    handover_delivered: bool
    caller_notice: str  # caller-facing marker (e.g. handover unavailable, Req 7.7)

    # --- End session (Req 7.5) ---------------------------------------------
    final_status: str
