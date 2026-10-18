"""Citizen-facing AI incident insights (``GET /incidents/insights``).

Builds a short situational summary for the mobile Incidents screen:

* ``local``  — the citizen-visible active incidents (Verified / Responding),
  ranked by distance from the caller when ``lat``/``lng`` are supplied.
* ``global`` — current GDACS events, ranked by alert level.

All facts (counts, distances, closest incident, risk level, highlights) are
computed deterministically here. The LLM is only asked to phrase the summary
and one piece of advice from those facts; on any LLM failure the rule-based
wording is returned instead, so the endpoint always answers.

Results are cached for a few minutes per scope / ~1 km origin cell so repeated
pulls-to-refresh do not trigger a new LLM call each time.
"""

from __future__ import annotations

import json
import math
from collections import Counter
from typing import Any, Dict, List, Optional, Tuple

from pydantic import BaseModel, Field

from app.core.cache import ttl_cache
from app.core.logger import logger
from app.services.base import get_myr_now_iso

DEFAULT_RADIUS_KM = 25.0
_CLOSE_KM = 10.0
_CACHE_SECONDS = 300
_LLM_TIMEOUT_S = 20

# Statuses a citizen sees in the mobile feed (Unverified / Resolved / Rejected
# reports are hidden there, so they are not summarised either).
_CITIZEN_VISIBLE_STATUSES = {"verified", "responding"}

_SEVERITY_RANK = {"critical": 0, "high": 1, "medium": 2, "low": 3}
_ALERT_RANK = {"red": 0, "orange": 1, "green": 2}

# Rule-based advice per hazard keyword (used when the LLM is unavailable).
_HAZARD_ADVICE: Tuple[Tuple[Tuple[str, ...], str], ...] = (
    (("flood", "banjir"), "Avoid low-lying roads and flood water, keep your emergency bag ready and follow official evacuation orders."),
    (("landslide", "tanah runtuh"), "Stay away from steep slopes and watch for cracks or tilting trees, especially during heavy rain."),
    (("haze", "air quality"), "Limit time outdoors, keep windows closed and wear an N95 mask if you must go out."),
    (("fire", "kebakaran"), "Keep clear of the area, avoid the smoke and do not block roads used by fire and rescue teams."),
    (("storm", "wind", "cyclone"), "Stay indoors away from windows and secure loose objects around your home."),
    (("earthquake", "tsunami"), "Move away from the coast if told to, and be ready for aftershocks."),
)


class _InsightText(BaseModel):
    summary: str = Field(min_length=1, max_length=400)
    advice: str = Field(min_length=1, max_length=240)


# ─── Helpers ────────────────────────────────────────────────────────────────

def _to_float(value: Any) -> Optional[float]:
    try:
        if value is None or isinstance(value, bool):
            return None
        out = float(value)
        return out if math.isfinite(out) else None
    except (TypeError, ValueError):
        return None


def _haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def _incident_type(incident: Dict[str, Any]) -> str:
    raw = incident.get("type")
    if not raw and isinstance(incident.get("disaster_types"), dict):
        raw = incident["disaster_types"].get("name")
    return str(raw or "Incident").strip() or "Incident"


def _place(incident: Dict[str, Any]) -> str:
    for key in ("district", "administrative_district", "state", "location"):
        value = str(incident.get(key) or "").strip()
        if value:
            return value
    return "an unknown location"


def _matches_query(fields: List[Any], query: Optional[str]) -> bool:
    if not query:
        return True
    needle = query.strip().lower()
    return any(needle in str(f or "").lower() for f in fields)


def _hazard_advice(hazard: str) -> Optional[str]:
    text = hazard.lower()
    for keywords, advice in _HAZARD_ADVICE:
        if any(k in text for k in keywords):
            return advice
    return None


def _type_breakdown(types: List[str]) -> str:
    counts = Counter(types).most_common(3)
    return ", ".join(f"{n} {t}" for t, n in counts)


def _phrase_with_llm(scope: str, facts: Dict[str, Any]) -> Optional[_InsightText]:
    """Ask the LLM to word the summary/advice from ``facts`` only."""
    try:
        from agent.models.llm import generate_structured

        audience = (
            "a member of the public in Malaysia checking incidents near them"
            if scope == "local"
            else "a member of the public in Malaysia checking major disasters worldwide"
        )
        prompt = (
            "You write short, calm safety briefings for the Vanguard disaster app.\n"
            f"Reader: {audience}.\n\n"
            "Use ONLY the facts in the JSON below. Do not invent incidents, numbers, "
            "places, casualties or response times. Never claim whether an event does or "
            "does not affect the reader, Malaysia or 'your area' unless a fact states it. "
            "If reader_location_known is false, do not mention distances or what is "
            "'near you'. If there is nothing near the reader, say so plainly and "
            "reassure without dismissing preparedness.\n\n"
            "Return:\n"
            "- summary: at most 2 sentences, plain language, addressed to the reader as 'you'.\n"
            "- advice: exactly 1 practical sentence the reader can act on now.\n\n"
            f"Facts:\n{json.dumps(facts, ensure_ascii=False, default=str)}"
        )
        return generate_structured(prompt, _InsightText, timeout=_LLM_TIMEOUT_S, retries=1)
    except Exception as exc:  # noqa: BLE001 — rule-based wording is the fallback
        logger.warning("incident insights: LLM phrasing failed (%s); using rules.", exc)
        return None


def _finish(scope: str, facts: Dict[str, Any], base: Dict[str, Any]) -> Dict[str, Any]:
    text = _phrase_with_llm(scope, facts)
    if text is not None:
        base["summary"] = text.summary.strip()
        base["advice"] = text.advice.strip()
        base["source"] = "ai"
    else:
        base["source"] = "rules"
    base["scope"] = scope
    base["generated_at"] = get_myr_now_iso()
    return base


# ─── Local scope ────────────────────────────────────────────────────────────

def _local_insight(
    lat: Optional[float], lng: Optional[float], query: Optional[str], radius_km: float
) -> Dict[str, Any]:
    from app.services.incident import incident_service

    incidents = [
        i
        for i in incident_service.list_incidents()
        if str(i.get("status") or "").strip().lower() in _CITIZEN_VISIBLE_STATUSES
        and _matches_query(
            [i.get("title"), _incident_type(i), i.get("district"), i.get("state"), i.get("location")],
            query,
        )
    ]

    has_origin = lat is not None and lng is not None
    nearby: List[Tuple[float, Dict[str, Any]]] = []
    if has_origin:
        for inc in incidents:
            ilat, ilng = _to_float(inc.get("lat")), _to_float(inc.get("lng"))
            if ilat is None or ilng is None:
                continue
            dist = _haversine_km(lat, lng, ilat, ilng)  # type: ignore[arg-type]
            if dist <= radius_km:
                nearby.append((dist, inc))
        nearby.sort(
            key=lambda d: (
                _SEVERITY_RANK.get(str(d[1].get("severity") or "").lower(), 9) > 1,
                d[0],
            )
        )

    highlights: List[str] = []
    facts: Dict[str, Any] = {
        "search_filter": query or None,
        "active_incidents_nationwide": len(incidents),
        "nationwide_by_type": dict(Counter(_incident_type(i) for i in incidents).most_common(5)),
        "reader_location_known": has_origin,
    }
    if has_origin:
        facts["radius_km"] = radius_km

    if has_origin and nearby:
        closest_dist, closest = min(nearby, key=lambda d: d[0])
        severities = [str(i.get("severity") or "").lower() for _, i in nearby]
        critical_close = any(
            d <= _CLOSE_KM and str(i.get("severity") or "").lower() == "critical" for d, i in nearby
        )
        high_close = any(
            d <= _CLOSE_KM and str(i.get("severity") or "").lower() in {"critical", "high"} for d, i in nearby
        )
        if critical_close:
            risk = "Severe"
        elif "critical" in severities or high_close:
            risk = "High"
        else:
            risk = "Moderate"

        closest_type = _incident_type(closest)
        highlights.append(
            f"Closest: {closest_type} in {_place(closest)}, {closest_dist:.1f} km away"
            f" ({closest.get('severity') or 'severity unknown'}, {closest.get('status')})"
        )
        highlights.append(
            f"{len(nearby)} active incident{'s' if len(nearby) != 1 else ''} within "
            f"{radius_km:g} km: {_type_breakdown([_incident_type(i) for _, i in nearby])}"
        )
        for dist, inc in nearby[1:3]:
            highlights.append(f"{_incident_type(inc)} in {_place(inc)}, {dist:.1f} km ({inc.get('severity') or 'n/a'})")
        if len(incidents) > len(nearby):
            highlights.append(f"{len(incidents)} active incidents nationwide")

        summary = (
            f"There {'is' if len(nearby) == 1 else 'are'} {len(nearby)} active incident"
            f"{'s' if len(nearby) != 1 else ''} within {radius_km:g} km of you. "
            f"The closest is a {closest_type.lower()} in {_place(closest)}, about {closest_dist:.1f} km away."
        )
        advice = _hazard_advice(closest_type) or (
            "Follow official instructions and keep your phone charged in case you need to move."
        )
        facts["nearby_incidents"] = [
            {
                "type": _incident_type(i),
                "place": _place(i),
                "distance_km": round(d, 1),
                "severity": i.get("severity"),
                "status": i.get("status"),
                "title": i.get("title"),
            }
            for d, i in nearby[:5]
        ]
        facts["overall_risk_near_reader"] = risk
    else:
        risk = "Low"
        if has_origin:
            summary = f"No active incidents are reported within {radius_km:g} km of you."
        elif incidents:
            summary = "Turn on location to see incidents near you."
        else:
            summary = "There are no active incidents reported right now."
        if incidents:
            summary += (
                f" {len(incidents)} incident{'s are' if len(incidents) != 1 else ' is'} active elsewhere in Malaysia "
                f"({_type_breakdown([_incident_type(i) for i in incidents])})."
            )
            top = sorted(incidents, key=lambda i: _SEVERITY_RANK.get(str(i.get("severity") or "").lower(), 9))[:2]
            for inc in top:
                prefix = "Elsewhere: " if has_origin else ""
                highlights.append(f"{prefix}{_incident_type(inc)} in {_place(inc)} ({inc.get('severity') or 'n/a'})")
            if not has_origin:
                risk = None  # personal risk unknown without a location
        advice = "Stay prepared: keep an emergency bag ready and check alerts before travelling."
        no_nearby: list[dict[str, Any]] = []
        facts["nearby_incidents"] = no_nearby
        facts["overall_risk_near_reader"] = risk

    base = {
        "summary": summary,
        "highlights": highlights[:4],
        "advice": advice,
        "risk_level": risk,
        "nearby_count": len(nearby),
        "radius_km": radius_km,
    }
    return _finish("local", facts, base)


# ─── Global scope ───────────────────────────────────────────────────────────

def _global_insight(query: Optional[str]) -> Dict[str, Any]:
    from app.services.gdacs.gdacs_service import get_live_global_disasters

    events = [
        e
        for e in get_live_global_disasters()
        if str(e.get("isCurrent", True)).lower() != "false"
        and _matches_query([e.get("title"), e.get("hazardType"), e.get("country")], query)
    ]
    events.sort(key=lambda e: _ALERT_RANK.get(str(e.get("alertLevel") or "").lower(), 9))

    alerts = Counter(str(e.get("alertLevel") or "Unknown") for e in events)
    red, orange = alerts.get("Red", 0), alerts.get("Orange", 0)
    risk = "High" if red else ("Moderate" if orange else "Low")

    highlights: List[str] = []
    for e in [e for e in events if str(e.get("alertLevel")).lower() in {"red", "orange"}][:3]:
        where = str(e.get("country") or "").strip() or "open sea / unspecified area"
        highlights.append(f"{e.get('alertLevel')} alert: {e.get('hazardType')} — {where}")
    if events:
        highlights.append(
            f"{len(events)} current global events: {_type_breakdown([str(e.get('hazardType') or 'Other') for e in events])}"
        )

    if red or orange:
        summary = (
            f"GDACS is tracking {len(events)} current disasters worldwide, including "
            f"{red} red and {orange} orange alert{'s' if red + orange != 1 else ''}."
        )
    elif events:
        summary = f"GDACS is tracking {len(events)} current disasters worldwide, all at green (low-impact) alert level."
    else:
        summary = "No current global disaster events are reported by GDACS."
    advice = "If you have family or travel plans in an affected country, check official local advisories."

    facts = {
        "search_filter": query or None,
        "reader_location_known": False,
        "current_events": len(events),
        "by_alert_level": dict(alerts),
        "by_hazard": dict(Counter(str(e.get("hazardType") or "Other") for e in events).most_common(5)),
        "top_events": [
            {
                "title": e.get("title"),
                "hazard": e.get("hazardType"),
                "alert": e.get("alertLevel"),
                "country": e.get("country") or None,
            }
            for e in events[:5]
        ],
    }
    base = {"summary": summary, "highlights": highlights[:4], "advice": advice, "risk_level": risk}
    return _finish("global", facts, base)


# ─── Public entry ───────────────────────────────────────────────────────────

@ttl_cache(ttl_seconds=_CACHE_SECONDS)
def _cached_insight(
    scope: str, lat: Optional[float], lng: Optional[float], query: Optional[str], radius_km: float
) -> Dict[str, Any]:
    if scope == "global":
        return _global_insight(query)
    return _local_insight(lat, lng, query, radius_km)


def get_incident_insight(
    scope: str = "local",
    lat: Optional[float] = None,
    lng: Optional[float] = None,
    query: Optional[str] = None,
    radius_km: float = DEFAULT_RADIUS_KM,
) -> Dict[str, Any]:
    """Return the insight payload for ``scope`` ('local' | 'global')."""
    scope = "global" if scope.lower() == "global" else "local"
    q = (query or "").strip() or None
    # Round the origin to ~1 km so nearby callers share a cache entry.
    rlat = round(lat, 2) if lat is not None and lng is not None else None
    rlng = round(lng, 2) if lat is not None and lng is not None else None
    radius = min(max(float(radius_km), 1.0), 200.0)
    return _cached_insight(scope, rlat, rlng, q, radius)
