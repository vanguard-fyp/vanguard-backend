"""Voice-call agent state (Req 10).

Fields are filled progressively by the per-turn call nodes
(``receive_utterance`` -> ``understand_turn`` -> ``find_places`` -> ``record_reply``) plus the
explicitly-invoked ``handover`` and ``end_session`` steps. ``total=False`` keeps
partial state valid during graph execution.
"""

from typing import Any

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
    utterances: list[dict[str, Any]]  # running list of {"role", "content"} turns
    active: bool  # set by receive_utterance guard; False short-circuits the turn

    origin: dict[str, Any]  # caller's GPS position {"lat", "lng"} when the phone shared it

    # --- Understanding + reply (Req 7.1, 7.2) ------------------------------
    intent: str  # find_place | handover | guidance | chat
    need: str | None  # shelter | medical | medicine | police | fire (find_place only)
    reply: str  # spoken answer for this turn
    ai_answered: bool  # False when no model answered and basic routing was used
    places: list[dict[str, Any]]  # real nearby places suggested this turn (best first)
    steps: list[str]  # the reply as a one-item list (older clients read this)

    # --- Extraction (Req 7.3, 7.4) -----------------------------------------
    extracted: dict[str, Any]  # {location, hazard_type}, null-equivalent when absent

    # --- Handover (Req 7.6, 7.7) -------------------------------------------
    handover_requested: bool
    handover_signal: dict[str, Any]  # structured signal emitted to the human matching flow
    handover_delivered: bool
    caller_notice: str  # caller-facing marker (e.g. handover unavailable, Req 7.7)
    ai_context: dict[str, Any]  # handover notes for the human helper (voice_rooms.ai_context)

    # --- End session (Req 7.5) ---------------------------------------------
    final_status: str
