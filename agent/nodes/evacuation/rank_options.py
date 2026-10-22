"""Evacuation node: ``rank_options`` (deterministic scoring + LLM wording).

Runs after ``select_candidates`` (real-world OSM places, nearest-first) and
helps the citizen choose the most suitable destination for what they need
(``state['need']``: ``shelter`` | ``medical`` | ``medicine``):

1. A need-dependent mix of the nearest places is routed concurrently via OSRM
   (e.g. for ``shelter``: up to 4 evacuation centres / halls, 2 hospitals and
   1 clinic), so the nearest few pharmacies cannot crowd out every shelter.
2. Each routed option is scored in code (0-100) on:
   * travel time (each minute over the fastest option costs 1/30, linear),
   * fit for the need (place type; an evacuation centre beats a community
     hall for shelter, a hospital with an emergency department wins for
     medical help, a pharmacy for medicine),
   * hazard exposure of the road route (active incident zones it crosses,
     the same circles drawn on the mobile map), and
   * spare capacity when known (under 10 % free counts as nearly full).
3. Every option gets its own safety level (Safe / Caution / Avoid) with the
   reasons behind it — see ``_safety`` — not just the top pick.
4. Destinations inside a hazard zone are dropped unless nothing else is
   reachable. The top options (with reasons) go on ``state['options']``;
   ``state['candidates']`` is re-ordered so ``route`` picks the best one, and
   the fetched OSRM routes are passed on ``state['prerouted']``.
5. The LLM writes one sentence explaining the top pick, from these facts only;
   a rule-based sentence is used if the LLM is unavailable.

If ranking cannot run (no origin, OSRM down, ...) the node leaves the
nearest-first candidate order untouched.
"""

from __future__ import annotations

import math
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from pydantic import BaseModel, Field

from app.core.logger import logger
from agent.state.evacuation_state import EvacuationState
from agent.tools import gis

_TOP_N = 3
_OSRM_WORKERS = 4  # the public OSRM demo server rate-limits bursts

_W_TIME = 0.40
_W_FIT = 0.25
_W_ROUTE = 0.20
_W_CAPACITY = 0.15
_TIME_WINDOW_MIN = 30.0
_NEARLY_FULL = 0.10

# Safety thresholds.
_LONG_TRIP_MIN = 45
_FAR_KM = 25.0
_NEAR_ZONE_KM = 0.5

NEEDS = ("shelter", "medical", "medicine")

# How many of each category to route, per need (nearest first).
_POOL: dict[str, dict[str, int]] = {
    "shelter": {"Shelter": 4, "Hospital": 2, "Clinic": 1, "Pharmacy": 0},
    "medical": {"Hospital": 3, "Clinic": 3, "Shelter": 1, "Pharmacy": 1},
    "medicine": {"Pharmacy": 4, "Clinic": 2, "Hospital": 1, "Shelter": 0},
}

_SEVERITY_RANK = {"critical": 3, "high": 2, "medium": 1, "low": 0}
_LEVEL_RANK = {"Safe": 0, "Caution": 1, "Avoid": 2}


_LLM_BUDGET_S = 4.0  # the citizen is waiting: past this, use the rule sentence


class _Recommendation(BaseModel):
    recommendation: str = Field(min_length=1, max_length=200)


def _as_float(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        out = float(value)
        return out if math.isfinite(out) else None
    except (TypeError, ValueError):
        return None


def _haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = math.radians(lat2 - lat1), math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * 6371.0 * math.asin(math.sqrt(a))


def _need(state: EvacuationState) -> str:
    need = str(state.get("need") or "shelter").strip().lower()
    return need if need in NEEDS else "shelter"


# Words a genuine place of each type usually has in its name (English / Malay).
# Map providers let businesses pick their own category, so a lab company or a
# shop can appear as a "hospital" or "pharmacy"; such names get half the fit.
_NAME_HINTS: dict[str, tuple[str, ...]] = {
    "Hospital": ("hospital", "medical cent", "pusat perubatan", "specialist", "pakar", "kesihatan", "health"),
    "Clinic": ("klinik", "clinic", "poliklinik", "kesihatan", "health", "medical", "perubatan", "doctor", "dr "),
    "Pharmacy": ("farmasi", "pharmacy", "guardian", "watsons", "caring", "alpro", "big pharmacy", "apotek", "chemist"),
    "Shelter": ("dewan", "hall", "balai raya", "community", "komuniti", "masyarakat", "civic", "pps",
                "majlis", "pusat", "centre", "center", "sekolah", "school"),
}


def _name_matches(poi: dict[str, Any]) -> bool:
    hints = _NAME_HINTS.get(str(poi.get("category")))
    if not hints:
        return True
    name = f" {str(poi.get('name') or '').lower()} "
    return any(h in name for h in hints)


def _fit(poi: dict[str, Any], need: str) -> float:
    """0-1 suitability of the place type for the need (halved when the name
    does not look like that type of place)."""
    base = _type_fit(poi, need)
    return base if _name_matches(poi) else base * 0.5


def _type_fit(poi: dict[str, Any], need: str) -> float:
    cat = str(poi.get("category") or "")
    kind = str(poi.get("kind") or cat)
    if need == "shelter":
        if cat == "Shelter":
            return {"Evacuation centre": 1.0, "Community hall": 0.9}.get(kind, 0.8)
        return {"Hospital": 0.5, "Clinic": 0.3, "Pharmacy": 0.1}.get(cat, 0.0)
    if need == "medical":
        if cat == "Hospital":
            return 1.0 if poi.get("emergency_department") else 0.9
        return {"Clinic": 0.8, "Pharmacy": 0.3, "Shelter": 0.2}.get(cat, 0.0)
    return {"Pharmacy": 1.0, "Clinic": 0.7, "Hospital": 0.6, "Shelter": 0.1}.get(cat, 0.0)


_ZONES_TTL_S = 30.0
_zones_cache: tuple[float, list[dict[str, Any]]] | None = None


def _hazard_zones() -> list[dict[str, Any]] | None:
    """Active incident impact circles (same source as the mobile map layer).

    Returns ``None`` (not ``[]``) when the zones could not be read, so no route
    is ever called "clear of hazards" when that was not actually checked.
    A successful read is reused for a few seconds, so the planner's three tabs
    (requested back to back) share one database query.
    """
    global _zones_cache
    now = time.monotonic()
    if _zones_cache is not None and _zones_cache[0] > now:
        return [dict(z) for z in _zones_cache[1]]
    try:
        from app.services.mobile import evacuation_service

        zones = []
        for area in evacuation_service.list_affected_areas(strict=True):
            lat = _as_float(area.get("center_lat"))
            lng = _as_float(area.get("center_lng"))
            radius_m = _as_float(area.get("radius_meters"))
            if lat is None or lng is None or radius_m is None:
                continue
            zones.append(
                {
                    "name": str(area.get("name") or "Active hazard zone"),
                    "type": str(area.get("disaster_type") or "Hazard"),
                    "severity": str(area.get("severity") or "Medium"),
                    "lat": lat,
                    "lng": lng,
                    "radius_km": radius_m / 1000.0,
                }
            )
        _zones_cache = (now + _ZONES_TTL_S, zones)
        return [dict(z) for z in zones]
    except Exception as exc:  # noqa: BLE001 — ranking still works without zones
        logger.warning("evacuation.rank_options: hazard zones unavailable: %s", exc)
        return None


def _zones_containing(lat: float, lng: float, zones: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [z for z in zones if _haversine_km(lat, lng, z["lat"], z["lng"]) <= z["radius_km"]]


def _zones_crossed(points: list[list[float]], zones: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Zones whose circle contains any route vertex (points are OSRM ``[lng, lat]``)."""
    if not zones or not points:
        return []
    step = max(1, len(points) // 400)  # cap the work on very long polylines
    hit: dict[str, dict[str, Any]] = {}
    for pair in points[::step]:
        lng, lat = pair[0], pair[1]
        for z in zones:
            if z["name"] not in hit and _haversine_km(lat, lng, z["lat"], z["lng"]) <= z["radius_km"]:
                hit[z["name"]] = z
    return list(hit.values())


def _nearest_zone_gap_km(lat: float, lng: float, zones: list[dict[str, Any]]) -> tuple[float, dict[str, Any]] | None:
    """Distance from a point to the nearest zone edge (0 when inside)."""
    best: tuple[float, dict[str, Any]] | None = None
    for z in zones:
        gap = max(0.0, _haversine_km(lat, lng, z["lat"], z["lng"]) - z["radius_km"])
        if best is None or gap < best[0]:
            best = (gap, z)
    return best


def _capacity(poi: dict[str, Any]) -> tuple[int | None, float | None]:
    """``(places_left, fraction_free)``; ``None`` when occupancy is unknown."""
    cur = _as_float(poi.get("capacity_current"))
    cap = _as_float(poi.get("capacity_max"))
    if cur is None or cap is None or cap <= 0:
        return None, None
    left = max(0, int(cap - cur))
    return left, max(0.0, min(1.0, left / cap))


def _safety(
    opt: dict[str, Any],
    zones: list[dict[str, Any]],
    origin_zones: list[dict[str, Any]],
    zones_known: bool = True,
) -> tuple[str, list[str]]:
    """Safe / Caution / Avoid for one option, with every reason that applies.

    Zones the citizen is already inside are not counted as "passing through":
    any route out has to cross them, so they are reported as "leave this zone"
    (Caution) instead of making every option Avoid.
    """
    level = "Safe"
    reasons: list[str] = []

    def raise_to(new: str, why: str) -> None:
        nonlocal level
        if _LEVEL_RANK[new] > _LEVEL_RANK[level]:
            level = new
        reasons.append(why)

    if not zones_known:
        raise_to("Caution", "Hazard zones could not be checked right now; follow official alerts")
    for z in origin_zones:
        if not opt["destination_in_hazard_zone"]:
            raise_to("Caution", f"You are inside {z['name']}; this route leads out of it")
    for z in opt["crossed"]:
        sev = z["severity"].lower()
        if _SEVERITY_RANK.get(sev, 1) >= _SEVERITY_RANK["critical"]:
            raise_to("Avoid", f"Route goes through a critical {z['type'].lower()} zone ({z['name']})")
        else:
            raise_to("Caution", f"Route passes a {sev} {z['type'].lower()} zone ({z['name']})")
    if opt["destination_in_hazard_zone"]:
        raise_to("Avoid", "Destination is inside an active hazard zone")
    else:
        near = _nearest_zone_gap_km(opt["lat"], opt["lng"], zones)
        if near and near[0] <= _NEAR_ZONE_KM:
            raise_to("Caution", f"Destination is {round(near[0] * 1000)} m from {near[1]['name']}")
    if opt["capacity_free"] is not None:
        if opt["capacity_left"] == 0:
            raise_to("Avoid", "Reported full")
        elif opt["capacity_free"] < _NEARLY_FULL:
            raise_to("Caution", f"Nearly full ({opt['capacity_left']} places left)")
    if opt["eta_minutes"] > _LONG_TRIP_MIN:
        raise_to("Caution", f"Long trip ({opt['eta_minutes']} min) means more time exposed on the road")
    if opt["distance_km"] > _FAR_KM:
        raise_to("Caution", f"Far away ({opt['distance_km']:.0f} km)")
    if not reasons:
        reasons.append("No active hazard zones on or near the route")
    return level, reasons


def _reasons(opt: dict[str, Any], need: str, zones_known: bool = True) -> list[str]:
    """Plain-language 'why this place' list (travel time first)."""
    out = [f"{opt['eta_minutes']} min drive ({opt['distance_km']:.1f} km)"]
    kind = opt["kind"]
    if opt["category"] == "Shelter":
        if kind == "Evacuation centre":
            out.append("Mapped as an evacuation centre")
        else:
            out.append(f"{kind}: check it is opened as a relief centre (PPS)")
    elif opt["category"] == "Hospital":
        out.append("Hospital with emergency department" if opt["emergency_department"] else "Hospital")
    elif opt["category"] == "Clinic":
        out.append("Clinic: for non-critical injuries")
    elif opt["category"] == "Pharmacy":
        out.append("Pharmacy: medicine and first-aid supplies, not a place to shelter")
    if opt["capacity_left"] is not None:
        if (opt["capacity_free"] or 0) < _NEARLY_FULL:
            out.append(f"Nearly full: only {opt['capacity_left']} places left")
        else:
            out.append(f"{round((opt['capacity_free'] or 0) * 100)}% space left ({opt['capacity_left']} places)")
    if not zones_known:
        out.append("Hazard zones could not be checked")
    elif opt["crossed"]:
        out.append("Route passes through " + ", ".join(z["name"] for z in opt["crossed"][:2]))
    else:
        out.append("Route avoids active hazard zones")
    if not opt.get("name_matches", True):
        out.append(f"Listed as a {opt['category'].lower()} on the map, but the name does not look like one: confirm before going")
    hours = opt.get("opening_hours")
    if hours and opt["category"] in ("Clinic", "Pharmacy") and "24/7" not in str(hours):
        out.append(f"Opening hours: {hours}")
    return out


def _pool(candidates: list[dict[str, Any]], need: str) -> list[dict[str, Any]]:
    caps = dict(_POOL[need])
    pool: list[dict[str, Any]] = []
    for poi in candidates:  # already nearest-first
        cat = str(poi.get("category") or "")
        if caps.get(cat, 0) > 0 and _as_float(poi.get("lat")) is not None and _as_float(poi.get("lng")) is not None:
            pool.append(poi)
            caps[cat] -= 1
    return pool


def _rule_recommendation(options: list[dict[str, Any]], need: str, zones_known: bool = True) -> str:
    best = options[0]
    what = {"shelter": "a safe place to stay", "medical": "medical help", "medicine": "medicine and first aid"}[need]
    tail = "the route avoids active hazard zones" if not best["crossed"] else "take care on the marked hazard zones"
    if best.get("origin_zones") and not best["destination_in_hazard_zone"]:
        tail = "it takes you out of the hazard zone you are in"
        if best["crossed"]:
            tail += ", but take care on the other marked zones"
    if best["destination_in_hazard_zone"]:
        tail = "but it is inside a hazard zone; move further out if you can"
    if not zones_known:
        tail = "but hazard zones could not be checked, so follow official alerts on the way"
    return f"For {what}, {best['name']} is the best option: {best['eta_minutes']} min away and {tail}."


def _llm_recommendation(options: list[dict[str, Any]], need: str) -> str | None:
    try:
        from agent.models.llm import generate_structured

        facts = [
            {
                "rank": i + 1,
                "name": o["name"],
                "type": o["kind"],
                "eta_minutes": o["eta_minutes"],
                "distance_km": round(o["distance_km"], 1),
                "places_left": o["capacity_left"],
                "safety": o["safety_level"],
                "safety_reasons": o["safety_reasons"],
            }
            for i, o in enumerate(options)
        ]
        prompt = (
            f"You help a citizen in Malaysia who needs {need.replace('medicine', 'medicine / first aid')} "
            "choose where to go during a disaster. The options below are already ranked by the system "
            "(rank 1 is the recommendation). In ONE short sentence of at most 20 words, tell the citizen "
            "why rank 1 is recommended. Use only these facts; do not invent roads, conditions or numbers, "
            "and do not change the ranking.\n\n"
            f"Options: {facts}"
        )
        # Hard time budget: the LLM chain may walk several providers, and the
        # rule-based sentence is good enough when it is slow.
        pool = ThreadPoolExecutor(max_workers=1)
        # Gemini rejects per-request deadlines under 10 s; our own wait below
        # is the real budget (a slower answer is simply not used).
        future = pool.submit(generate_structured, prompt, _Recommendation, timeout=10, retries=1)
        pool.shutdown(wait=False)
        result = future.result(timeout=_LLM_BUDGET_S)
        return result.recommendation.strip()
    except Exception as exc:  # noqa: BLE001 — rule-based sentence is the fallback
        logger.warning("evacuation.rank_options: LLM recommendation failed: %s", exc)
        return None


def rank_options(state: EvacuationState) -> EvacuationState:
    """Score the nearest candidates and re-order them best-first (see module doc)."""
    if bool(state.get("no_route")) or bool(state.get("error")):
        return state

    candidates = list(state.get("candidates") or [])
    origin = state.get("origin") or {}
    olat, olng = _as_float(origin.get("lat")), _as_float(origin.get("lng"))
    if not candidates or olat is None or olng is None:
        return state

    need = _need(state)
    loaded = _hazard_zones()
    zones_known = loaded is not None
    zones = loaded or []
    origin_zones = _zones_containing(olat, olng, zones)
    origin_zone_names = {z["name"] for z in origin_zones}

    # Prefer places outside every hazard zone; only fall back to places inside
    # a zone when nothing else is nearby.
    outside = [
        p for p in candidates
        if _as_float(p.get("lat")) is not None
        and not _zones_containing(float(p["lat"]), float(p["lng"]), zones)
    ]
    pool = _pool(outside, need) or _pool(candidates, need)
    if not pool:
        return state

    def _route(poi: dict[str, Any]) -> Any:
        return gis.get_route((olat, olng), (float(poi["lat"]), float(poi["lng"])))

    with ThreadPoolExecutor(max_workers=min(_OSRM_WORKERS, len(pool))) as ex:
        routes = list(ex.map(_route, pool))

    if not any(routes):
        return state  # OSRM unavailable — keep nearest-first behaviour

    options: list[dict[str, Any]] = []
    for poi, route_data in zip(pool, routes):
        if route_data is None:
            continue
        left, free = _capacity(poi)
        plat, plng = float(poi["lat"]), float(poi["lng"])
        options.append(
            {
                "poi": poi,
                "route": route_data,
                "poi_id": poi.get("id"),
                "name": str(poi.get("name") or "Evacuation centre"),
                "category": poi.get("category"),
                "kind": poi.get("kind") or poi.get("category"),
                "lat": plat,
                "lng": plng,
                "address": poi.get("address"),
                "phone": poi.get("phone"),
                "opening_hours": poi.get("opening_hours"),
                "emergency_department": bool(poi.get("emergency_department")),
                "distance_km": float(route_data.distance_km),
                "eta_minutes": max(1, round(route_data.duration_min)),
                "capacity_left": left,
                "capacity_free": free,
                # Zones the citizen is already in are handled as "leave it".
                "crossed": [z for z in _zones_crossed(route_data.points, zones) if z["name"] not in origin_zone_names],
                "destination_in_hazard_zone": bool(_zones_containing(plat, plng, zones)),
                "name_matches": _name_matches(poi),
                "origin_zones": origin_zones,
            }
        )
    if not options:
        return state

    # Never send people INTO a hazard zone if any other option exists.
    options = [o for o in options if not o["destination_in_hazard_zone"]] or options

    fastest = min(o["eta_minutes"] for o in options)
    for o in options:
        time_score = max(0.0, 1.0 - (o["eta_minutes"] - fastest) / _TIME_WINDOW_MIN)
        if any(_SEVERITY_RANK.get(z["severity"].lower(), 1) >= 3 for z in o["crossed"]):
            route_score = 0.0
        else:
            route_score = max(0.0, 1.0 - 0.5 * len(o["crossed"]))
        free = o["capacity_free"]
        capacity_score = 0.5 if free is None else (0.0 if free < _NEARLY_FULL else free)
        o["score"] = round(
            100
            * (
                _W_TIME * time_score
                + _W_FIT * _fit(o["poi"], need)
                + _W_ROUTE * route_score
                + _W_CAPACITY * capacity_score
            )
        )
        o["safety_level"], o["safety_reasons"] = _safety(o, zones, origin_zones, zones_known)
        o["reasons"] = _reasons(o, need, zones_known)

    # Safer options first, then by score.
    options.sort(key=lambda o: (_LEVEL_RANK[o["safety_level"]] == 2, -o["score"], o["eta_minutes"]))
    top = options[:_TOP_N]

    ranked = {id(o["poi"]) for o in options}
    state["candidates"] = [o["poi"] for o in options] + [p for p in candidates if id(p) not in ranked]
    state["prerouted"] = {str(o["poi_id"]): o["route"] for o in options if o["poi_id"] is not None}
    state["need"] = need
    state["hazard_zones_checked"] = zones_known
    state["recommendation"] = _llm_recommendation(top, need) or _rule_recommendation(top, need, zones_known)
    state["options"] = [
        {
            "destination_poi_id": None,
            "destination_ref": str(o["poi_id"]) if o["poi_id"] is not None else None,
            "destination_name": o["name"],
            "category": o["category"],
            "kind": o["kind"],
            "address": o["address"],
            "phone": o["phone"],
            "opening_hours": o["opening_hours"],
            "source": o["poi"].get("source"),
            "dest_lat": o["lat"],
            "dest_lng": o["lng"],
            "distance_km": round(o["distance_km"], 2),
            "eta_minutes": o["eta_minutes"],
            "capacity_left": o["capacity_left"],
            "capacity_percent_free": None if o["capacity_free"] is None else round(o["capacity_free"] * 100),
            "hazard_zones": [z["name"] for z in o["crossed"]],
            "score": o["score"],
            "reasons": o["reasons"],
            "safety_level": o["safety_level"],
            "safety_reasons": o["safety_reasons"],
            "points": [[float(p[0]), float(p[1])] for p in o["route"].points],
        }
        for o in top
    ]
    return state


__all__ = ["rank_options", "NEEDS"]
