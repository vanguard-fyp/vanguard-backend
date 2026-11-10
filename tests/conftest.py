"""Shared fixtures: a patched in-memory Supabase and deterministic externals."""

from __future__ import annotations

import os
import sys

import pytest

os.environ.setdefault("ENV", "test")

from tests.fakes import FakeSupabase, assessment_unique_checks  # noqa: E402

INCIDENT_ID = "11111111-1111-4111-8111-111111111111"
AREA_ID = "22222222-2222-4222-8222-222222222222"
FLOOD_TYPE_ID = "33333333-3333-4333-8333-333333333333"
TEAM_A = "44444444-4444-4444-8444-444444444444"
TEAM_B = "55555555-5555-4555-8555-555555555555"
OFFICER_ID = "66666666-6666-4666-8666-666666666666"

# A 10 km × ~11 km box around Kota Bharu used as the district boundary.
AREA_POLYGON = {
    "type": "Polygon",
    "coordinates": [[[102.20, 6.08], [102.30, 6.08], [102.30, 6.18], [102.20, 6.18], [102.20, 6.08]]],
}


# Tests never use the real Postgres checkpointer (AGENT_CHECKPOINT_DSN from
# .env.development): call graphs get an in-process MemorySaver instead.
# Set to "" rather than removed: load_dotenv() never overrides an existing
# variable, and the checkpointer ignores blank values.
os.environ["AGENT_CHECKPOINT_DSN"] = ""
os.environ["DATABASE_URL"] = ""


@pytest.fixture(autouse=True)
def _no_real_database(monkeypatch):
    """Keep legacy tests and imported client aliases on an isolated database."""
    from app.core import database
    from app.services import base

    db = FakeSupabase()
    seed(db)
    monkeypatch.setattr(database, "_supabase_client", db)
    monkeypatch.setattr(base, "get_supabase_client", lambda: db)


@pytest.fixture(autouse=True)
def _default_system_settings(monkeypatch):
    """Runtime thresholds use their code defaults unless a test stores overrides."""
    from app.services.system import settings_service

    settings_service.clear_cache()
    monkeypatch.setattr(settings_service, "_load_rows", lambda: {})
    yield
    settings_service.clear_cache()


@pytest.fixture(autouse=True)
def _no_real_climate_history(monkeypatch, tmp_path):
    """Tests never download climate history or touch the real cache file."""
    from app.services.intelligence import climatology

    monkeypatch.setattr(climatology, "fetch_summary", lambda lat, lng, river_point=None: None)
    monkeypatch.setattr(climatology, "find_main_river", lambda area: None)
    monkeypatch.setattr(climatology, "CACHE_FILE", tmp_path / "climatology.json")
    monkeypatch.setattr(climatology, "_store", {})
    monkeypatch.setattr(climatology, "_loaded", False)


@pytest.fixture(autouse=True)
def _no_real_terrain(monkeypatch, tmp_path):
    """Tests never call the elevation API or touch the real terrain cache (slope unknown)."""
    from app.services.intelligence import terrain

    monkeypatch.setattr(terrain, "_fetch_elevations", lambda coords: None)
    monkeypatch.setattr(terrain, "CACHE_FILE", tmp_path / "terrain.json")
    monkeypatch.setattr(terrain, "_store", {})
    monkeypatch.setattr(terrain, "_loaded", False)


@pytest.fixture(autouse=True)
def _no_real_official_warnings(monkeypatch):
    """Tests never call the data.gov.my warning feed: no warnings in force by default."""
    from app.services.intelligence import official_warnings

    official_warnings.clear_cache()
    monkeypatch.setattr(official_warnings, "_fetch", lambda: [])


@pytest.fixture(autouse=True)
def _no_real_relief_centres(monkeypatch):
    """Tests never call the JKM feed: no centres open by default."""
    from app.services.intelligence import relief_centres

    relief_centres.clear_cache()
    monkeypatch.setattr(relief_centres, "_fetch", lambda: [])


@pytest.fixture(autouse=True)
def _no_real_push_dispatch(monkeypatch):
    """Tests never hand push jobs to a real worker, whatever .env.development
    says; a test that needs dispatch sets the mode and stubs httpx itself."""
    from app.core.config import settings

    monkeypatch.setattr(settings, "PUSH_DISPATCH_MODE", "off")


@pytest.fixture(autouse=True)
def _no_real_llm_providers(monkeypatch):
    """Tests never reach a real LLM: keys from .env.development are blanked.

    Tests that need a model stub ``generate_structured``/``generate_text`` (see
    ``externals``) or set a key explicitly.
    """
    from agent.config.settings import agent_settings
    from agent.models import llm

    monkeypatch.setattr(agent_settings, "GEMINI_API_KEY", "")
    monkeypatch.setattr(agent_settings, "FALLBACK_LLM_API_KEY", "")
    monkeypatch.setattr(agent_settings, "GROQ_API_KEY", "")
    # Real-world place providers stay offline too (tests stub get_places).
    monkeypatch.setattr(agent_settings, "GOOGLE_PLACES_API_KEY", "")
    monkeypatch.setattr(agent_settings, "GEOAPIFY_API_KEY", "")
    llm.reset_cooldowns()


def seed(db: FakeSupabase) -> None:
    db.tables["disaster_types"] = [{"id": FLOOD_TYPE_ID, "name": "Flood"}]
    db.tables["administrative_areas"] = [
        {
            "id": AREA_ID, "state": "Kelantan", "district": "Kota Bharu", "state_code": "03",
            "district_code": "0302", "population": 568_900, "population_year": 2024,
            "centroid_lat": 6.13, "centroid_lng": 102.25, "geometry": AREA_POLYGON,
            "bbox": [102.20, 6.08, 102.30, 6.18],
        }
    ]
    db.tables["users"] = [{"id": OFFICER_ID, "name": "Officer A", "role": "Disaster Management Officer", "agency": "NADMA"}]
    db.tables["incidents"] = [
        {
            "id": INCIDENT_ID, "display_id": "INC-2026-001", "title": "Flood at Kampung Sireh",
            "disaster_type_id": FLOOD_TYPE_ID, "location": "Kampung Sireh", "state": "Kelantan",
            "district": "Kota Bharu", "lat": 6.125, "lng": 102.238, "severity": "High",
            "disaster_level": "Level 2: State", "occurred_at": "2026-10-10T01:00:00+00:00",
            "source": "APM Patrol", "status": "Verified", "affected_population": 0,
            "casualties_count": 2, "infrastructure_damage": "Moderate", "accessibility_score": 30,
            "weather_condition": None, "description": "River overflow into houses.",
            "ai_priority_score": None, "media_urls": [],
            "field_verification": {"affected_population": "unknown", "weather_condition": "unknown"},
        }
    ]
    db.tables["rescue_teams"] = [
        {"id": TEAM_A, "display_id": "TEAM-BOMBA-001", "name": "BOMBA Kota Bharu", "agency": "BOMBA",
         "personnel_count": 12, "lat": 6.12, "lng": 102.24, "status": "Available", "is_active": True,
         "specialization": "Flood rescue", "equipment": [], "vehicles": [], "current_location": "KB",
         "contact_number": "1", "commander": "A"},
        {"id": TEAM_B, "display_id": "TEAM-APM-002", "name": "APM Kelantan", "agency": "APM",
         "personnel_count": 10, "lat": 6.20, "lng": 102.30, "status": "Available", "is_active": True,
         "specialization": None, "equipment": [], "vehicles": [], "current_location": "KB",
         "contact_number": "2", "commander": "B"},
    ]
    db.tables["mission_assignments"] = []
    db.tables["missions"] = []
    db.tables["incident_assessments"] = []
    db.tables["incident_logs"] = []
    db.tables["incident_impact_snapshots"] = []


@pytest.fixture()
def fake_db(monkeypatch):
    db = FakeSupabase()
    seed(db)
    assessment_unique_checks(db)
    for name, mod in list(sys.modules.items()):
        if (name.startswith("app.") or name.startswith("agent.")) and hasattr(mod, "require_supabase"):
            monkeypatch.setattr(mod, "require_supabase", lambda db=db: db, raising=False)
    from app.services.geo import administrative_area_service as aas

    aas.clear_area_cache()
    yield db
    aas.clear_area_cache()


@pytest.fixture()
def externals(monkeypatch):
    """Deterministic weather, routing and LLM."""
    from agent.config.settings import agent_settings
    from agent.tools.gis import routing
    from agent.tools.gis.types import RouteData
    from agent.tools.weather.get_forecast import HourlyPrecipitation

    hourly = HourlyPrecipitation(
        times=[f"2026-10-10T{h % 24:02d}:00" for h in range(72)],
        precip_mm=[5.0] * 12 + [1.0] * 60,  # 60 mm in first 12 h, then 1 mm/h
        timezone="Asia/Kuala_Lumpur", retrieved_at="2026-10-10T03:00:00+00:00",
        source_url="https://api.open-meteo.com/v1/forecast", latitude=6.125, longitude=102.238,
    )
    state = {"hourly": hourly, "llm": None, "llm_error": None}
    monkeypatch.setattr("agent.tools.weather.get_hourly_precipitation", lambda lat, lng, hours=72: state["hourly"])
    # Hazard-specific feeds are unavailable unless a test provides them.
    state.update({"conditions": None, "river": None, "pm25": None, "hotspots": None})
    monkeypatch.setattr("agent.tools.weather.get_fire_hotspots", lambda lat, lng, *a, **_: state["hotspots"])
    state["quakes"] = None
    monkeypatch.setattr("agent.tools.disaster.get_recent_earthquakes", lambda lat, lng, *a, **_: state["quakes"])
    from app.services.intelligence.hazard_evidence import clear_fetch_cache

    clear_fetch_cache()
    monkeypatch.setattr("agent.tools.weather.get_hourly_conditions", lambda lat, lng, hours=72: state["conditions"])
    monkeypatch.setattr("agent.tools.weather.get_river_discharge", lambda lat, lng, **_: state["river"])
    monkeypatch.setattr("agent.tools.weather.get_river_discharge_batch", lambda points, **_: None)
    monkeypatch.setattr("agent.tools.weather.get_pm25_series", lambda lat, lng, **_: state["pm25"])
    monkeypatch.setattr(routing, "get_route", lambda a, b: RouteData(distance_km=3.2, duration_min=7.5, points=[]))
    monkeypatch.setattr("agent.tools.gis.accessibility.get_route", lambda a, b: RouteData(distance_km=3.2, duration_min=7.5, points=[]))
    monkeypatch.setattr(agent_settings, "GEMINI_API_KEY", "test-key")
    # Real-world places (shelter evidence) and the photo check stay offline.
    state["places"] = [
        {"id": "osm-way-1", "name": "Dewan Test", "category": "Shelter", "kind": "Community hall",
         "lat": 6.13, "lng": 102.24, "distance_km": 0.8, "source": "OpenStreetMap"},
        {"id": "osm-way-2", "name": "Hospital Test", "category": "Hospital", "kind": "Hospital",
         "lat": 6.14, "lng": 102.25, "distance_km": 2.1, "source": "OpenStreetMap"},
    ]
    monkeypatch.setattr("agent.tools.gis.places.get_places", lambda lat, lng, radius_km: list(state["places"]))

    def _no_vision(*_a, **_k):
        raise RuntimeError("vision offline in tests")

    monkeypatch.setattr("agent.models.llm.generate_structured_with_images", _no_vision)

    def fake_structured(prompt, schema, **_):
        if state["llm_error"]:
            raise state["llm_error"]
        return schema.model_validate(state["llm"] or {
            "impact_summary": "Flooding affects riverside homes; reported casualties need medical support.",
            "key_impacts": ["Residential flooding"],
            "access_considerations": ["Moderate infrastructure damage reported"],
            "recommended_action": "Prepare boat-capable teams and confirm evacuation needs.",
            "action_rationale": "High reported severity with low accessibility.",
            "urgency": "Within 6h",
            "uncertainties": ["Affected population not reported"],
            "missing_evidence": ["Field count of affected households"],
        })

    def fake_text(prompt, **_):
        raise RuntimeError("no llm text in tests")

    monkeypatch.setattr("agent.models.llm.generate_structured", fake_structured)
    monkeypatch.setattr("agent.models.llm.generate_text", fake_text)
    return state
