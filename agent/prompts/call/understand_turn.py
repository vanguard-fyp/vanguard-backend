"""Prompt + schema for one AI emergency-call turn (Req 7.1-7.3).

A single structured LLM call per turn does three jobs:

* **understand** what the caller wants (``intent``, and ``need`` when they are
  looking for a place),
* **extract** ``location`` / ``hazard_type`` when the caller stated them, and
* **reply** in a calm, speakable way.

Facts about real places (names, distances, travel times, safety) are never
written by the model: when ``intent`` is ``find_place`` the agent looks them up
and composes that part of the answer from the data.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

Intent = Literal["find_place", "handover", "guidance", "chat"]
Need = Literal["shelter", "hospital", "medical", "medicine", "police", "fire"]


class CallTurnUnderstanding(BaseModel):
    """Structured result of one caller turn."""

    intent: Intent = Field(
        description=(
            "find_place: the caller wants the nearest/a nearby shelter, hospital, clinic, "
            "pharmacy, police or fire station, or asks where to go. "
            "handover: the caller asks for a real person, a human, a responder, an operator "
            "or a volunteer. guidance: the caller describes an emergency or asks what to do. "
            "chat: greetings, thanks or anything else."
        )
    )
    need: Need | None = Field(
        default=None,
        description=(
            "Only for find_place. shelter = evacuation centre / safe place / relief centre; "
            "hospital = the caller asked for a hospital specifically; "
            "medical = clinic, doctor or any medical help; "
            "medicine = pharmacy, medicine, drugs; police; fire = fire station / bomba."
        ),
    )
    location: str | None = Field(
        default=None, description="Place, address or landmark the caller stated, or null."
    )
    hazard_type: str | None = Field(
        default=None,
        description="Hazard the caller described (flood, fire, landslide, injury, ...), or null.",
    )
    reply: str = Field(
        description=(
            "What to say back, spoken aloud: at most 3 short sentences, under 60 words, "
            "no lists or markdown. For guidance give the most urgent safety action first. "
            "For find_place leave this empty: the agent answers with the real places itself. "
            "For handover say you are connecting them to a person now."
        )
    )
    safety_tip: str | None = Field(
        default=None,
        description=(
            "find_place only: one short safety sentence when the caller described danger or "
            "an injury (e.g. keep the injured person still), otherwise null. Never mention "
            "place names, distances or directions here."
        ),
    )


def build_understand_turn_prompt(
    utterance: str,
    history: list[dict[str, str]],
    *,
    has_location: bool,
) -> str:
    """Build the per-turn prompt from the latest message and the conversation so far."""
    lines = []
    for turn in history[-12:]:
        content = str(turn.get("content", "")).strip()
        if content:
            role = "Caller" if str(turn.get("role", "caller")) == "caller" else "Assistant"
            lines.append(f"{role}: {content}")
    transcript = "\n".join(lines) if lines else "(start of call)"
    gps = (
        "The caller's phone shared its GPS position, so nearby places CAN be looked up."
        if has_location
        else "The caller's GPS position is NOT available; if they want a nearby place, "
        "ask them to turn on location or say where they are."
    )
    return (
        "You are Vanguard AI, the voice assistant of a Malaysian disaster-response app. "
        "You talk to citizens during floods, fires, landslides and medical emergencies "
        "while a human responder can be connected on request. Be calm, warm and brief; "
        "the reply is read aloud. Answer in the caller's language (English or Malay).\n\n"
        "Rules:\n"
        "- Never invent place names, distances, phone numbers, arrival times or that help "
        "has been dispatched.\n"
        "- The only phone numbers you may give are Malaysia's official lines: 999 (police and "
        "ambulance), 994 (Bomba fire and rescue), 991 (Civil Defence APM), 112 from a mobile.\n"
        "- For a life-threatening situation, tell them to call 999 (or 994 for fire) as well.\n"
        "- Use the conversation so far; do not ask for details the caller already gave.\n"
        f"- {gps}\n\n"
        f"Conversation so far:\n{transcript}\n\n"
        f"Latest caller message: {utterance}"
    )


__all__ = ["CallTurnUnderstanding", "build_understand_turn_prompt"]
