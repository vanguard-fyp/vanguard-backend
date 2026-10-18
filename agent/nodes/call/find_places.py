"""Call node 3: ``find_places`` (real nearby places for the caller).

Runs only when ``understand_turn`` decided the caller is looking for a place.

* shelter / medical / medicine use the evacuation planner
  (:func:`agent.agents.evacuation_agent.run_evacuation_route`): real places,
  road travel time and hazard-zone safety, cached per location so repeat
  questions answer instantly. Places rated "Avoid" are never suggested.
* police / fire use the same real-world places source (straight-line distance).

The facts in the answer (names, distances, times, safety) come from the data,
never from the model. Without the caller's GPS position the node asks them to
turn on location instead of guessing.
"""

from __future__ import annotations

from typing import Any

from app.core.logger import logger
from agent.state.call_state import CallState

_MAX_PLACES = 3
_SERVICE_CATEGORY = {"police": "Police", "fire": "Fire & Rescue"}
_LABEL = {
    "shelter": "safe shelter",
    "hospital": "hospital",
    "medical": "medical help",
    "medicine": "pharmacy",
    "police": "police station",
    "fire": "fire station",
}


def _valid_origin(origin: Any) -> dict[str, Any] | None:
    try:
        lat, lng = float(origin["lat"]), float(origin["lng"])
    except (TypeError, KeyError, ValueError):
        return None
    if -90 <= lat <= 90 and -180 <= lng <= 180 and not (lat == 0 and lng == 0):
        return {"lat": lat, "lng": lng}
    return None


def _from_planner(origin: dict[str, Any], need: str) -> list[dict[str, Any]]:
    from agent.agents.evacuation_agent import run_evacuation_route

    # A hospital request uses the medical plan with hospitals moved to the front.
    result = run_evacuation_route(origin, persist=False, need="medical" if need == "hospital" else need)
    places = []
    for opt in result.options:
        if opt.safety_level == "Avoid":
            continue
        places.append(
            {
                "name": opt.destination_name,
                "category": opt.category,
                "kind": opt.kind,
                "address": opt.address,
                "phone": opt.phone,
                "lat": opt.dest_lat,
                "lng": opt.dest_lng,
                "distance_km": round(opt.distance_km, 1),
                "eta_minutes": opt.eta_minutes,
                "safety_level": opt.safety_level,
                "safety_note": (opt.safety_reasons or [None])[0],
                "source": opt.source,
            }
        )
    if need == "hospital":
        hospitals = [p for p in places if p["category"] == "Hospital"]
        if not hospitals:
            hospitals = _from_category(origin, "Hospital", radius_km=25)
        places = hospitals + [p for p in places if p["category"] != "Hospital"]
    return places[:_MAX_PLACES]


def _from_category(origin: dict[str, Any], category: str, radius_km: float = 15) -> list[dict[str, Any]]:
    """Nearest places of one category (straight-line distance, no route check)."""
    from agent.tools.gis import get_places

    services = category in _SERVICE_CATEGORY.values()
    rows = [
        p for p in get_places(origin["lat"], origin["lng"], radius_km, services=services)
        if p.get("category") == category
    ]
    return [
        {
            "name": p.get("name"),
            "category": category,
            "kind": None,
            "address": p.get("address"),
            "phone": p.get("phone"),
            "lat": p["lat"],
            "lng": p["lng"],
            "distance_km": round(p["distance_km"], 1),
            "eta_minutes": None,
            "safety_level": None,
            "safety_note": None,
            "source": p.get("source"),
        }
        for p in rows[:_MAX_PLACES]
    ]


def _describe(places: list[dict[str, Any]], need: str) -> str:
    label = _LABEL.get(need, "place")
    best = places[0]
    where = f"{best['distance_km']} km away"
    if best.get("eta_minutes") is not None:
        where += f", about {best['eta_minutes']} minutes by car"
    # Planner results are ranked on travel time, safety and fit, not distance alone.
    lead = "The nearest" if best.get("eta_minutes") is None else "The most suitable"
    text = f"{lead} {label} I found is {best['name']}, {where}."
    if best.get("safety_level") == "Safe":
        text += " The route avoids the reported hazard zones."
    elif best.get("safety_level") == "Caution" and best.get("safety_note"):
        text += f" Take care: {best['safety_note'].rstrip('.')}."
    if len(places) > 1:
        alt = places[1]
        text += f" Another option is {alt['name']}, {alt['distance_km']} km away."
    text += " Tap Navigate below for directions."
    return text


def find_places(state: CallState) -> CallState:
    """Look up real places for a ``find_place`` turn and add them to the reply."""
    if state.get("active") is False or state.get("intent") != "find_place":
        state["places"] = []
        return state

    need = state.get("need") or "shelter"
    prefix = (state.get("reply") or "").strip()
    origin = _valid_origin(state.get("origin"))
    if origin is None:
        state["places"] = []
        if not prefix:
            prefix = (
                f"I need your location to find the nearest {_LABEL.get(need, 'place')}. "
                "Please turn on location for Vanguard, or tell me where you are."
            )
        state["reply"] = prefix
        return state

    try:
        places = (
            _from_category(origin, _SERVICE_CATEGORY[need])
            if need in _SERVICE_CATEGORY
            else _from_planner(origin, need)
        )
    except Exception as exc:  # noqa: BLE001 — the call must keep going
        logger.warning("call.find_places: lookup failed for need=%s: %s", need, exc)
        places = None

    if places:
        facts = _describe(places, need)
    elif places is None:
        facts = (
            "I couldn't reach the places service just now. Open the Map tab for nearby "
            "facilities, or call 999 if you need urgent help."
        )
    else:
        facts = (
            f"I couldn't find a reachable {_LABEL.get(need, 'place')} near you. "
            "Call 999 if you need urgent help, and I can connect you to a human responder."
        )
    state["places"] = places or []
    state["reply"] = f"{prefix} {facts}".strip()
    return state


__all__ = ["find_places"]
