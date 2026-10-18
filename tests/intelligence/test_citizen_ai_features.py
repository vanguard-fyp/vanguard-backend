"""Tests for the citizen-facing AI features (no network / no real DB / no LLM).

* Report credibility check (app/services/intelligence/credibility.py)
* Evacuation option ranking (agent/nodes/evacuation/rank_options.py)
* Incident insights (app/services/incident/insight_service.py)
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from agent.tools.gis.types import RouteData
from app.services.intelligence import credibility as cred
from tests.fakes import FakeSupabase

JPEG = b"\xff\xd8\xff\xe0" + b"0" * 64
NOW = datetime.now(UTC)


def _no_llm(*_a: Any, **_k: Any) -> Any:
    raise RuntimeError("LLM offline in tests")


@pytest.fixture(autouse=True)
def _offline_llm(monkeypatch: pytest.MonkeyPatch) -> None:
    import agent.models.llm as llm

    monkeypatch.setattr(llm, "generate_structured", _no_llm)
    monkeypatch.setattr(llm, "generate_structured_with_images", _no_llm)
    monkeypatch.setattr(llm, "generate_text", _no_llm)


def _db() -> FakeSupabase:
    db = FakeSupabase()
    db.tables["disaster_types"] = [{"id": "dt-flood", "name": "Flood"}]
    db.tables["users"] = [
        {"id": "u-citizen", "role": "Citizen Reporter"},
        {"id": "u-other", "role": "Citizen Reporter"},
        {"id": "u-third", "role": "Citizen Reporter"},
        {"id": "u-officer", "role": "NADMA Lead Officer"},
    ]
    db.tables["incidents"] = []
    return db


def _incident(db: FakeSupabase, **kw: Any) -> dict[str, Any]:
    row = {
        "id": kw.pop("id", f"inc-{len(db.tables['incidents'])}"),
        "type": "Flood",
        "disaster_type_id": "dt-flood",
        "source": "Citizen Report",
        "status": "Unverified",
        "reported_by_user_id": "u-citizen",
        "lat": 3.07,
        "lng": 101.52,
        "occurred_at": NOW.isoformat(),
        "description": "Water rising fast on Jalan Kebun, cars stuck, about knee deep near the school.",
        "media_urls": [],
    }
    row.update(kw)
    db.tables["incidents"].append(row)
    return row


WET = {"rain_forecast": {"next_24h_mm": 80, "heavy_rain_threshold_mm_24h": 50}}
DRY = {"rain_forecast": {"next_24h_mm": 0, "heavy_rain_threshold_mm_24h": 50}}


# ─── credibility ────────────────────────────────────────────────────────────

def test_official_report_with_supporting_weather_is_likely_genuine() -> None:
    db = _db()
    inc = _incident(db, source="JPS Water Sensor", reported_by_user_id="u-officer")
    out = cred.assess_credibility(db, inc, "flood", WET)
    assert out["status"] == "ok"
    assert out["verdict"] == "Likely genuine"
    assert out["is_official_source"] is True
    assert out["advisory_only"] is True


def test_independent_nearby_reports_corroborate_but_same_reporter_does_not() -> None:
    db = _db()
    inc = _incident(db)
    _incident(db, reported_by_user_id="u-citizen", lat=3.071)  # same person again
    lone = cred.assess_credibility(db, inc, "flood", {})
    corr = next(s for s in lone["signals"] if s["key"] == "corroboration")
    assert corr["points"] == 0

    _incident(db, reported_by_user_id="u-other", lat=3.072)
    _incident(db, reported_by_user_id="u-third", lng=101.53)
    _incident(db, reported_by_user_id="u-other", lat=3.5)  # > 5 km away: ignored
    out = cred.assess_credibility(db, inc, "flood", WET)
    corr = next(s for s in out["signals"] if s["key"] == "corroboration")
    assert corr["effect"] == "supports" and "2 other independent" in corr["detail"]
    assert out["verdict"] == "Likely genuine"


def test_photo_mismatch_and_manipulation_suggest_possibly_false(monkeypatch: pytest.MonkeyPatch) -> None:
    import agent.models.llm as llm

    db = _db()
    db.storage.objects[("incident_media", "a.jpg")] = JPEG
    inc = _incident(db, media_urls=["storage://incident_media/a.jpg"])

    def fake_vision(prompt: str, images: list, schema: Any, **_: Any) -> Any:
        assert images and images[0][1] == "image/jpeg"
        return schema(images=[{
            "shows_claimed_hazard": "no",
            "signs_of_manipulation_or_ai": True,
            "looks_like_screenshot_or_stock": False,
            "observation": "A dry street on a sunny day with warped signage.",
        }])

    monkeypatch.setattr(llm, "generate_structured_with_images", fake_vision)
    out = cred.assess_credibility(db, inc, "flood", DRY)
    assert out["vision"]["status"] == "assessed"
    assert out["verdict"] == "Possibly false"
    assert "do not dismiss" in out["suggestion"]


def test_unavailable_vision_and_device_paths_are_neutral() -> None:
    db = _db()
    inc = _incident(db, media_urls=["/data/user/0/app/cache/img.jpg"])
    out = cred.assess_credibility(db, inc, "flood", {})
    assert out["vision"]["status"] == "media_unreachable"
    photo = next(s for s in out["signals"] if s["key"] == "photos")
    assert photo["points"] == 0

    db.storage.objects[("incident_media", "b.jpg")] = JPEG
    inc2 = _incident(db, media_urls=["storage://incident_media/b.jpg"])
    out2 = cred.assess_credibility(db, inc2, "flood", {})
    assert out2["vision"]["status"] == "vision_unavailable"
    assert out2["verdict"] == "Needs verification"


def test_credibility_never_writes_to_incidents() -> None:
    db = _db()
    inc = _incident(db)
    cred.assess_credibility(db, inc, "flood", WET)
    assert ("incidents", "update") not in db.calls


# ─── evacuation ranking ─────────────────────────────────────────────────────

def _poi(pid: str, name: str, cur: int | None, cap: int | None, lat: float, lng: float, cat: str = "Shelter") -> dict:
    return {"id": pid, "name": name, "category": cat, "kind": "Community hall" if cat == "Shelter" else cat,
            "capacity_current": cur, "capacity_max": cap, "lat": lat, "lng": lng, "source": "osm"}


def _rank(
    monkeypatch: pytest.MonkeyPatch,
    pois: list[dict],
    etas: dict[str, float],
    zones: list[dict] | None,
    need: str = "shelter",
    origin: tuple[float, float] = (3.0, 101.0),
    route_via: tuple[float, float] | None = None,
) -> dict:
    from agent.nodes.evacuation import rank_options as mod  # noqa: F401
    import sys

    ro = sys.modules["agent.nodes.evacuation.rank_options"]

    def fake_route(o, dest):
        poi = next(p for p in pois if (p["lat"], p["lng"]) == dest)
        via = [[route_via[1], route_via[0]]] if route_via else []
        return RouteData(distance_km=etas[poi["id"]] / 2, duration_min=etas[poi["id"]],
                         points=[[o[1], o[0]], *via, [dest[1], dest[0]]])

    monkeypatch.setattr(ro.gis, "get_route", fake_route)
    monkeypatch.setattr(ro, "_hazard_zones", lambda: zones)
    state = {"origin": {"lat": origin[0], "lng": origin[1]}, "candidates": list(pois), "need": need}
    return ro.rank_options(state)


def _zone(name: str, lat: float, lng: float, radius_km: float, severity: str = "High") -> dict:
    return {"name": name, "type": "Flood", "severity": severity, "lat": lat, "lng": lng, "radius_km": radius_km}


def test_nearly_full_nearest_shelter_is_not_recommended(monkeypatch: pytest.MonkeyPatch) -> None:
    pois = [_poi("a", "Tiny hall", 98, 100, 3.01, 101.01), _poi("b", "Big centre", 100, 500, 3.02, 101.02)]
    out = _rank(monkeypatch, pois, {"a": 3, "b": 10}, [])
    assert [o["destination_name"] for o in out["options"]][0] == "Big centre"
    assert any("Nearly full" in r for r in out["options"][1]["reasons"])
    assert out["candidates"][0]["id"] == "b"  # downstream route node picks the best
    assert out["recommendation"]  # rule-based sentence when the LLM is offline


def test_destination_inside_hazard_zone_is_dropped(monkeypatch: pytest.MonkeyPatch) -> None:
    pois = [_poi("a", "Flooded school", 0, 300, 3.01, 101.01), _poi("b", "Dry hall", 0, 300, 3.05, 101.05)]
    zone = {"name": "Flood Zone", "type": "Flood", "severity": "High", "lat": 3.01, "lng": 101.01, "radius_km": 0.5}
    out = _rank(monkeypatch, pois, {"a": 3, "b": 12}, [zone])
    names = [o["destination_name"] for o in out["options"]]
    assert names == ["Dry hall"]


def test_ranking_keeps_original_order_when_osrm_down(monkeypatch: pytest.MonkeyPatch) -> None:
    import sys

    from agent.nodes.evacuation import rank_options as _  # noqa: F401

    ro = sys.modules["agent.nodes.evacuation.rank_options"]
    monkeypatch.setattr(ro.gis, "get_route", lambda o, d: None)
    monkeypatch.setattr(ro, "_hazard_zones", lambda: [])
    pois = [_poi("a", "A", 0, 10, 3.01, 101.01), _poi("b", "B", 0, 10, 3.02, 101.02)]
    out = ro.rank_options({"origin": {"lat": 3.0, "lng": 101.0}, "candidates": list(pois)})
    assert [p["id"] for p in out["candidates"]] == ["a", "b"]
    assert "options" not in out


def test_need_changes_which_place_type_wins(monkeypatch: pytest.MonkeyPatch) -> None:
    pois = [
        _poi("ph", "Farmasi A", None, None, 3.01, 101.01, "Pharmacy"),
        _poi("hall", "Dewan B", None, None, 3.02, 101.02),
        _poi("hosp", "Hospital C", None, None, 3.03, 101.03, "Hospital"),
    ]
    etas = {"ph": 3, "hall": 4, "hosp": 5}
    assert _rank(monkeypatch, pois, etas, [], "shelter")["options"][0]["destination_name"] == "Dewan B"
    assert _rank(monkeypatch, pois, etas, [], "medical")["options"][0]["destination_name"] == "Hospital C"
    assert _rank(monkeypatch, pois, etas, [], "medicine")["options"][0]["destination_name"] == "Farmasi A"


def test_every_option_gets_a_safety_level_with_reasons(monkeypatch: pytest.MonkeyPatch) -> None:
    pois = [_poi("a", "Hall A", None, None, 3.05, 101.05), _poi("b", "Hall B", 0, 100, 3.06, 101.06)]
    crit = _zone("Critical Flood Zone", 3.03, 101.03, 0.5, "Critical")
    out = _rank(monkeypatch, pois, {"a": 50, "b": 6}, [crit], route_via=(3.03, 101.03))
    by_name = {o["destination_name"]: o for o in out["options"]}
    assert by_name["Hall A"]["safety_level"] == "Avoid"  # critical zone on the route
    assert any("critical" in r for r in by_name["Hall A"]["safety_reasons"])
    assert any("Long trip" in r for r in by_name["Hall A"]["safety_reasons"])
    assert out["options"][-1]["safety_level"] == "Avoid"  # Avoid options sort last


def test_being_inside_a_zone_means_leave_it_not_avoid(monkeypatch: pytest.MonkeyPatch) -> None:
    here = _zone("Kampung Flood Zone", 3.0, 101.0, 2.0)
    pois = [_poi("in", "Dewan Dalam", None, None, 3.005, 101.005), _poi("out", "Dewan Luar", None, None, 3.05, 101.05)]
    out = _rank(monkeypatch, pois, {"in": 2, "out": 8}, [here])
    assert [o["destination_name"] for o in out["options"]] == ["Dewan Luar"]  # inside-zone place skipped
    opt = out["options"][0]
    assert opt["safety_level"] == "Caution"
    assert any("leads out of it" in r for r in opt["safety_reasons"])


def test_unknown_hazard_zones_are_never_called_safe(monkeypatch: pytest.MonkeyPatch) -> None:
    pois = [_poi("a", "Hall A", None, None, 3.01, 101.01)]
    out = _rank(monkeypatch, pois, {"a": 3}, None)
    opt = out["options"][0]
    assert opt["safety_level"] == "Caution"
    assert "Hazard zones could not be checked" in opt["reasons"]
    assert out["hazard_zones_checked"] is False


def test_handover_notes_capture_what_the_ai_learned(monkeypatch: pytest.MonkeyPatch) -> None:
    import sys

    import agent.nodes.call  # noqa: F401 — loads the module under its dotted name

    h = sys.modules["agent.nodes.call.handover"]
    monkeypatch.setattr(h, "_transcript", lambda room_id: [
        {"role": "caller", "content": "Water is entering my house"},
        {"role": "assistant", "content": "Move upstairs now."},
        {"role": "caller", "content": "My grandmother cannot walk"},
    ])
    ctx = h._build_ai_context(
        {"room_id": "r1"}, {"extracted": {"location": "Taman Sri Muda", "hazard_type": "flood"}, "requested_at": "t"}
    )
    assert ctx["location"] == "Taman Sri Muda"
    assert ctx["caller_said"] == ["Water is entering my house", "My grandmother cannot walk"]
    assert ctx["ai_advised"] == "Move upstairs now."


# ─── incident insights ──────────────────────────────────────────────────────

def _insights(monkeypatch: pytest.MonkeyPatch, incidents: list[dict]) -> Any:
    from app.core.cache import clear_cache
    from app.services.incident import incident_service, insight_service

    clear_cache()
    monkeypatch.setattr(incident_service, "list_incidents", lambda *a, **k: incidents)
    return insight_service


def test_local_insight_ranks_nearby_and_ignores_hidden_statuses(monkeypatch: pytest.MonkeyPatch) -> None:
    svc = _insights(monkeypatch, [
        {"type": "Flood", "status": "Responding", "severity": "Critical", "lat": 3.071, "lng": 101.521, "district": "Shah Alam"},
        {"type": "Landslide", "status": "Verified", "severity": "High", "lat": 3.15, "lng": 101.60, "district": "Gombak"},
        {"type": "Fire", "status": "Unverified", "severity": "Critical", "lat": 3.07, "lng": 101.52},  # hidden
        {"type": "Haze", "status": "Resolved", "severity": "High", "lat": 3.07, "lng": 101.52},  # hidden
    ])
    out = svc.get_incident_insight("local", lat=3.07, lng=101.52)
    assert out["source"] == "rules"
    assert out["nearby_count"] == 2
    assert out["risk_level"] == "Severe"  # Critical within 10 km
    assert out["highlights"][0].startswith("Closest: Flood in Shah Alam")
    assert "flood water" in out["advice"]


def test_local_insight_without_location_has_no_personal_risk(monkeypatch: pytest.MonkeyPatch) -> None:
    svc = _insights(monkeypatch, [
        {"type": "Flood", "status": "Responding", "severity": "High", "lat": 3.07, "lng": 101.52, "district": "Shah Alam"},
    ])
    out = svc.get_incident_insight("local")
    assert out["risk_level"] is None
    assert "Turn on location" in out["summary"]
    assert not any(h.startswith("Elsewhere") for h in out["highlights"])


def test_local_insight_far_away_is_low_and_labelled_elsewhere(monkeypatch: pytest.MonkeyPatch) -> None:
    svc = _insights(monkeypatch, [
        {"type": "Flood", "status": "Responding", "severity": "High", "lat": 6.12, "lng": 102.24, "district": "Kota Bharu"},
    ])
    out = svc.get_incident_insight("local", lat=3.07, lng=101.52)
    assert out["risk_level"] == "Low" and out["nearby_count"] == 0
    assert out["highlights"] == ["Elsewhere: Flood in Kota Bharu (High)"]


# ─── AI call: understanding and nearby places ───────────────────────────────

def _call_nodes():
    import sys

    import agent.nodes.call  # noqa: F401 — loads the modules under their dotted names

    return sys.modules["agent.nodes.call.understand_turn"], sys.modules["agent.nodes.call.find_places"]


@pytest.mark.parametrize(
    ("text", "intent", "need"),
    [
        ("Where is the nearest hospital?", "find_place", "hospital"),
        ("any pharmacy near me", "find_place", "medicine"),
        ("balai polis terdekat", "find_place", "police"),
        ("where should I go, water is rising", "find_place", "shelter"),
        ("I want to talk to a real person", "handover", None),
        ("there is smoke in the kitchen", "guidance", None),
    ],
)
def test_call_routing_without_a_model(text: str, intent: str, need: str | None) -> None:
    understand, _ = _call_nodes()
    out = understand.understand_turn({"active": True, "utterance": text, "utterances": []})
    assert (out["intent"], out["need"]) == (intent, need)
    assert out["ai_answered"] is False
    assert set(out["extracted"]) == {"location", "hazard_type"}


def test_call_keeps_details_given_earlier(monkeypatch: pytest.MonkeyPatch) -> None:
    import agent.models.llm as llm
    from agent.prompts.call.understand_turn import CallTurnUnderstanding

    understand, _ = _call_nodes()
    monkeypatch.setattr(llm, "generate_structured", lambda *a, **k: CallTurnUnderstanding(
        intent="find_place", need="shelter", location=None, hazard_type=None,
        reply="The nearest shelter is Made Up Hall.", safety_tip="Stay away from the water.",
    ))
    out = understand.understand_turn({
        "active": True, "utterance": "where do I go", "utterances": [],
        "extracted": {"location": "Taman Sri Muda", "hazard_type": "flood"},
    })
    assert out["extracted"] == {"location": "Taman Sri Muda", "hazard_type": "flood"}
    # Place facts never come from the model: only its safety tip is kept.
    assert out["reply"] == "Stay away from the water."


def test_find_places_needs_a_location() -> None:
    _, fp = _call_nodes()
    out = fp.find_places({"active": True, "intent": "find_place", "need": "medical", "reply": ""})
    assert out["places"] == []
    assert "location" in out["reply"].lower()


def test_find_places_uses_the_planner_and_skips_avoid(monkeypatch: pytest.MonkeyPatch) -> None:
    from agent.agents import evacuation_agent
    from agent.models.schemas import EvacuationOption, EvacuationRouteResult

    _, fp = _call_nodes()

    def opt(name: str, level: str, km: float, eta: int) -> EvacuationOption:
        return EvacuationOption(destination_name=name, category="Shelter", dest_lat=3.0, dest_lng=101.6,
                                distance_km=km, eta_minutes=eta, score=80, safety_level=level)

    seen: dict[str, Any] = {}

    def plan(origin: dict, **kw: Any) -> EvacuationRouteResult:
        seen.update(kw)
        return EvacuationRouteResult(destination_poi_id=None, destination_name=None, safety_level=None,
                                     options=[opt("Flooded Hall", "Avoid", 0.5, 1), opt("Dewan A", "Safe", 2.3, 4)])

    monkeypatch.setattr(evacuation_agent, "run_evacuation_route", plan)
    out = fp.find_places({"active": True, "intent": "find_place", "need": "shelter",
                          "reply": "", "origin": {"lat": 3.05, "lng": 101.69}})
    assert seen == {"persist": False, "need": "shelter"}
    assert [p["name"] for p in out["places"]] == ["Dewan A"]
    assert "Dewan A, 2.3 km away, about 4 minutes" in out["reply"]
    assert "Flooded Hall" not in out["reply"]


def test_find_places_lookup_failure_is_said_plainly(monkeypatch: pytest.MonkeyPatch) -> None:
    from agent.agents import evacuation_agent

    _, fp = _call_nodes()

    def broken(*_a: Any, **_k: Any) -> Any:
        raise RuntimeError("places down")

    monkeypatch.setattr(evacuation_agent, "run_evacuation_route", broken)
    out = fp.find_places({"active": True, "intent": "find_place", "need": "shelter",
                          "reply": "", "origin": {"lat": 3.05, "lng": 101.69}})
    assert out["places"] == []
    assert "couldn't reach" in out["reply"]


def test_call_turn_end_to_end_offline(monkeypatch: pytest.MonkeyPatch) -> None:
    from agent.agents.call_agent import handle_call_turn

    r = handle_call_turn("room-test-offline", "please connect me to a human responder")
    assert r.intent == "handover" and r.handover_suggested is True
    assert r.steps == [r.reply]


def test_call_turn_api_wrapper_passes_gps() -> None:
    """The API calls agent.app.entrypoints, which must forward the caller's position."""
    from agent.app.entrypoints import handle_call_turn

    r = handle_call_turn("room-test-gps", "talk to a human please", origin={"lat": 3.05, "lng": 101.69})
    assert r.handover_suggested is True


def test_request_handover_accepts_thread_id() -> None:
    """The API calls agent.app.entrypoints.request_handover forwarding thread_id."""
    from agent.app.entrypoints import request_handover

    result = request_handover(
        "room-test-handover",
        requester_id="user-123",
        extracted={"hazard_type": "flood"},
        thread_id="custom-thread-id",
    )
    assert result.handover_requested is True

