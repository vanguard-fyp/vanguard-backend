"""API-level tests: authorisation of side effects, media, geo/GIS, pagination,
capacity, resource advisory and announcement targeting."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import app.main
from app.core.security import get_current_user
from app.services.mission.capacity_service import aggregate_by_agency, compute_team_capacity
from tests.conftest import AREA_ID, INCIDENT_ID, OFFICER_ID, TEAM_A, TEAM_B

OFFICER = {"id": OFFICER_ID, "name": "Officer A", "role": "Disaster Management Officer", "agency": "NADMA"}
CITIZEN = {"id": "77777777-7777-4777-8777-777777777777", "name": "C", "role": "Citizen Reporter"}
DEV_FALLBACK = {**OFFICER, "id": "00000001-0000-4000-8000-000000000001", "role": "NADMA Lead Officer",
                "auth_source": "dev_fallback"}


@pytest.fixture()
def as_user():
    def set_user(user):
        app.main.app.dependency_overrides[get_current_user] = lambda: user
        return TestClient(app.main.app)

    yield set_user
    app.main.app.dependency_overrides.clear()


# --------------------------------------------------------------------------- dispatch
def _dispatch_body(**kw):
    body = {
        "title": "Rescue KB", "incident_id": INCIDENT_ID, "priority": "High", "objective": "Evacuate residents",
        "teams": [{"team_id": TEAM_A, "personnel": 4, "source": "ai"}, {"team_id": TEAM_B, "personnel": 2, "source": "officer"}],
        "approval": {"confirmed": True, "note": "ok"},
    }
    body.update(kw)
    return body


def test_dispatch_requires_permission(fake_db, as_user):
    assert as_user(CITIZEN).post("/api/v1/missions", json=_dispatch_body()).status_code == 403


def test_dispatch_rejects_dev_fallback_identity(fake_db, as_user):
    r = as_user(DEV_FALLBACK).post("/api/v1/missions", json=_dispatch_body())
    assert r.status_code == 401


def test_dispatch_requires_explicit_confirmation(fake_db, as_user):
    r = as_user(OFFICER).post("/api/v1/missions", json=_dispatch_body(approval={"confirmed": False}))
    assert r.status_code == 403
    assert fake_db.tables["missions"] == []


def test_dispatch_uses_token_identity_and_per_team_payload(fake_db, as_user):
    calls = []

    class _R:
        def __init__(self, data):
            self.data = data

        def execute(self):
            return self

    def rpc(name, params):
        calls.append((name, params))
        fake_db.tables["missions"].append({"id": "m1", "display_id": "MIS-2026-001", "title": "Rescue KB",
                                           "incident_id": INCIDENT_ID, "priority": "High", "status": "Pending",
                                           "objective": "x", "estimated_completion": "2030-01-01"})
        return _R({"mission_id": "m1", "assignments": []})

    fake_db.rpc = rpc
    body = _dispatch_body()
    body["approver_id"] = "attacker-supplied"  # must be ignored (extra field)
    r = as_user(OFFICER).post("/api/v1/missions", json=body)
    assert r.status_code == 201, r.text
    name, params = calls[0]
    payload = params["p_payload"]
    assert name == "dispatch_mission"
    assert payload["approver_id"] == OFFICER_ID
    assert payload["teams"] == [
        {"team_id": TEAM_A, "personnel": 4, "source": "ai"},
        {"team_id": TEAM_B, "personnel": 2, "source": "officer"},
    ]


def test_dispatch_maps_capacity_error(fake_db, as_user):
    def rpc(name, params):
        raise RuntimeError(f"{{'message': 'DISPATCH_INSUFFICIENT_CAPACITY:{TEAM_A}:9:2', 'code': 'P0001'}}")

    fake_db.rpc = rpc
    r = as_user(OFFICER).post("/api/v1/missions", json=_dispatch_body())
    assert r.status_code == 409
    d = r.json()["detail"]
    assert d["code"] == "DISPATCH_INSUFFICIENT_CAPACITY" and d["available"] == 2 and d["requested"] == 9


def test_dispatch_reports_missing_migration(fake_db, as_user):
    def rpc(name, params):
        raise RuntimeError("PGRST202 Could not find the function public.dispatch_mission")

    fake_db.rpc = rpc
    assert as_user(OFFICER).post("/api/v1/missions", json=_dispatch_body()).status_code == 503


def test_patch_mission_cannot_rewrite_teams(fake_db, as_user):
    fake_db.tables["missions"].append({"id": "m1", "display_id": "MIS-1", "title": "t", "incident_id": INCIDENT_ID,
                                       "priority": "High", "status": "Pending", "objective": "o", "estimated_completion": "x"})
    r = as_user(OFFICER).patch("/api/v1/missions/m1", json={"team_ids": [TEAM_B]})
    assert r.status_code == 422


# --------------------------------------------------------------------------- capacity
def test_capacity_counts_only_own_active_assignments():
    teams = [
        {"id": "A", "personnel_count": 12, "status": "Deployed", "is_active": True, "agency": "BOMBA"},
        {"id": "B", "personnel_count": 8, "status": "Available", "is_active": True, "agency": "BOMBA"},
        {"id": "C", "personnel_count": 5, "status": "Off Duty", "is_active": True, "agency": "APM"},
        {"id": "D", "personnel_count": 9, "status": "Available", "is_active": False, "agency": "APM"},
    ]
    assigns = [
        {"team_id": "A", "mission_id": "m1", "status": "On Scene", "assigned_personnel": 5},
        {"team_id": "A", "mission_id": "m2", "status": "Assigned", "assigned_personnel": 4},
        {"team_id": "A", "mission_id": "m3", "status": "Completed", "assigned_personnel": 3},
        {"team_id": "B", "mission_id": "m2", "status": "Assigned", "assigned_personnel": 2},
        {"team_id": "B", "mission_id": "m4", "status": "Assigned", "assigned_personnel": 6},  # mission closed
        {"team_id": "C", "mission_id": "m5", "status": "Assigned", "assigned_personnel": None},  # legacy unsized
    ]
    cap = compute_team_capacity(teams, assigns, {"m1": "In Progress", "m2": "Pending", "m4": "Aborted", "m5": "Pending"})
    assert cap["A"]["committed_personnel"] == 9 and cap["A"]["available_personnel"] == 3
    assert cap["A"]["active_assignment_count"] == 2
    assert cap["B"]["committed_personnel"] == 2 and cap["B"]["available_personnel"] == 6
    assert cap["C"]["eligible"] is False and cap["C"]["available_personnel"] == 0 and cap["C"]["unsized_assignments"] == 1
    agg = aggregate_by_agency(teams, cap)
    assert agg["BOMBA"] == {"total": 20, "deployed": 11, "available": 9, "unavailable": 0}
    assert agg["APM"]["total"] == 5  # inactive team D excluded


def test_team_list_exposes_capacity(fake_db, as_user):
    fake_db.tables["missions"].append({"id": "m-open", "status": "In Progress"})
    fake_db.tables["mission_assignments"].append(
        {"id": "x", "mission_id": "m-open", "team_id": TEAM_A, "status": "On Scene", "assigned_personnel": 7})
    teams = {t["id"]: t for t in as_user(OFFICER).get("/api/v1/missions/teams").json()}
    assert teams[TEAM_A]["available_personnel"] == 5 and teams[TEAM_A]["active_assignment_count"] == 1
    assert teams[TEAM_B]["available_personnel"] == 10 and teams[TEAM_B]["active_assignment_count"] == 0


def test_dashboard_capacity_uses_assignments(fake_db, as_user):
    from app.core import cache

    cache.clear_cache()
    fake_db.tables["missions"].append({"id": "m-open", "status": "In Progress"})
    fake_db.tables["mission_assignments"].append(
        {"id": "x", "mission_id": "m-open", "team_id": TEAM_A, "status": "On Scene", "assigned_personnel": 7})
    rows = {r["name"]: r for r in as_user(OFFICER).get("/api/v1/analytics/team-capacity").json()}
    assert rows["BOMBA"]["deployed"] == 7 and rows["BOMBA"]["available"] == 5 and rows["BOMBA"]["total"] == 12


# --------------------------------------------------------------------------- resources
def _seed_inventory(db):
    db.tables["warehouses"] = [{"id": "W1", "name": "KB Depot"}, {"id": "W2", "name": "KT Depot"}]
    db.tables["resource_types"] = [{"id": "RT1", "name": "Food pack", "unit": "packs"}]
    db.tables["warehouse_inventory"] = [
        {"id": "I1", "warehouse_id": "W1", "resource_type_id": "RT1", "stock_level": 40, "min_threshold": 20,
         "updated_at": "2026-10-09T00:00:00+00:00"},
        {"id": "I2", "warehouse_id": "W2", "resource_type_id": "RT1", "stock_level": 300, "min_threshold": 50,
         "updated_at": "2026-10-09T00:00:00+00:00"},
    ]
    db.tables["resource_requests"] = [
        {"id": "R1", "display_id": "REQ-1", "resource_type_id": "RT1", "warehouse_id": "W1", "quantity_requested": 60,
         "urgency": "High", "status": "Pending Approval", "requested_by_user_id": OFFICER_ID, "agency": "APM",
         "district": "Kota Bharu", "justification": "x", "requested_at": "2026-10-10T00:00:00+00:00"},
    ]


def test_stock_advisory_deterministic_findings(fake_db, as_user, externals):
    _seed_inventory(fake_db)
    externals["llm"] = None
    from agent.config.settings import agent_settings

    agent_settings.GEMINI_API_KEY = ""
    body = as_user(OFFICER).get("/api/v1/resources/inventory/advisory").json()
    first = body["items"][0]
    assert first["warehouse_id"] == "W1" and first["shortfall"] == 20 and first["risk"] == "high"
    assert first["transfer_options"][0]["warehouse_id"] == "W2"
    assert first["transfer_options"][0]["spare_quantity"] == 250
    assert body["explanation"]["status"] == "not_requested"  # no LLM call on page load
    assert body["advisory_only"] is True


def test_request_recommendation_uses_request_warehouse(fake_db, as_user, externals):
    _seed_inventory(fake_db)
    from agent.config.settings import agent_settings

    agent_settings.GEMINI_API_KEY = ""
    body = as_user(OFFICER).get("/api/v1/resources/requests/R1/recommendation").json()
    assert body["available_quantity"] == 40  # W1 stock, not W2
    assert body["decision"] == "approve_partial" and body["recommended_quantity"] == 40
    assert body["alternatives"][0]["warehouse_id"] == "W2"
    assert body["confidence"] is None and body["advisory_only"] is True
    # Advisory never changes stock.
    assert fake_db.tables["warehouse_inventory"][0]["stock_level"] == 40


def test_resource_approval_ignores_client_approver(fake_db, as_user):
    _seed_inventory(fake_db)
    fake_db.tables["resource_requests"][0]["quantity_requested"] = 10
    r = as_user(OFFICER).post("/api/v1/resources/requests/R1/approve",
                              json={"approver": "Mallory", "approver_user_id": "99999999-9999-4999-8999-999999999999"})
    assert r.status_code == 200, r.text
    assert fake_db.tables["resource_requests"][0]["approved_by_user_id"] == OFFICER_ID
    assert fake_db.tables["warehouse_inventory"][0]["stock_level"] == 30


def test_resource_approval_forbidden_for_citizen(fake_db, as_user):
    _seed_inventory(fake_db)
    assert as_user(CITIZEN).post("/api/v1/resources/requests/R1/approve").status_code == 403
    assert fake_db.tables["warehouse_inventory"][0]["stock_level"] == 40


def test_status_patch_cannot_bypass_approval(fake_db, as_user):
    _seed_inventory(fake_db)
    r = as_user(OFFICER).patch("/api/v1/resources/requests/R1/status", params={"status": "Approved"})
    assert r.status_code == 409  # approval only via /approve
    r = as_user(OFFICER).patch("/api/v1/resources/requests/R1/status", params={"status": "Delivered"})
    assert r.status_code == 409  # cannot skip Approved/Dispatched


# --------------------------------------------------------------------------- announcements
def _ann(**kw):
    body = {"title": "Evacuate", "category": "Evacuation Order", "target_type": "District",
            "target_state": "kelantan", "target_districts": ["kota bharu"], "severity": "High",
            "content": "Move to PPS", "issued_by_user_id": "99999999-9999-4999-8999-999999999999"}
    body.update(kw)
    return body


def test_announcement_targets_canonicalised_and_issuer_from_token(fake_db, as_user):
    fake_db.tables["announcements"] = []
    r = as_user(OFFICER).post("/api/v1/announcements", json=_ann())
    assert r.status_code == 201, r.text
    row = fake_db.tables["announcements"][0]
    assert row["target_state"] == "Kelantan" and row["target_districts"] == ["Kota Bharu"]
    assert row["issued_by_user_id"] == OFFICER_ID


def test_announcement_rejects_district_outside_state(fake_db, as_user):
    fake_db.tables["announcements"] = []
    r = as_user(OFFICER).post("/api/v1/announcements", json=_ann(target_districts=["Petaling"]))
    assert r.status_code == 422 and fake_db.tables["announcements"] == []


def test_announcement_unauthorised(fake_db, as_user):
    fake_db.tables["announcements"] = []
    assert as_user(CITIZEN).post("/api/v1/announcements", json=_ann()).status_code == 403


def test_announcement_admin_data_unavailable(fake_db, as_user):
    fake_db.tables["announcements"] = []
    fake_db.tables["administrative_areas"] = []
    from app.services.geo import administrative_area_service as aas

    aas.clear_area_cache()
    assert as_user(OFFICER).post("/api/v1/announcements", json=_ann()).status_code == 503


# --------------------------------------------------------------------------- media
PNG = b"\x89PNG\r\n\x1a\n" + b"\0" * 64
MP4 = b"\0\0\0\x18ftypmp42" + b"\0" * 64


def test_media_upload_private_ref_and_signed_url(fake_db, as_user):
    c = as_user(OFFICER)
    r = c.post("/api/v1/incidents/media", files={"file": ("a.png", PNG, "image/png")})
    assert r.status_code == 201, r.text
    ref = r.json()["ref"]
    assert ref.startswith("storage://incident_media/incidents/") and ref.endswith(".png")
    fake_db.tables["incidents"][0]["media_urls"] = [ref, "https://public.example/x.jpg"]
    media = c.get(f"/api/v1/incidents/{INCIDENT_ID}/media").json()
    assert media[0]["status"] == "available" and media[0]["url"].startswith("https://signed.example/")
    assert media[1]["url"] == "https://public.example/x.jpg"


@pytest.mark.parametrize("data, ctype, code", [
    (b"GIF89a....", "image/gif", 415),
    (b"%PDF-1.4", "application/pdf", 415),
    (PNG, "video/mp4", 415),  # declared family mismatch
    (b"", "image/png", 422),
])
def test_media_upload_validation(fake_db, as_user, data, ctype, code):
    r = as_user(OFFICER).post("/api/v1/incidents/media", files={"file": ("f", data, ctype)})
    assert r.status_code == code


def test_media_upload_size_limit(fake_db, as_user, monkeypatch):
    from app.services.incident import media_service

    monkeypatch.setattr(media_service, "MAX_IMAGE_BYTES", 10)
    r = as_user(OFFICER).post("/api/v1/incidents/media", files={"file": ("a.png", PNG, "image/png")})
    assert r.status_code == 413


def test_media_storage_failure_is_distinct(fake_db, as_user):
    fake_db.storage.fail = True
    r = as_user(OFFICER).post("/api/v1/incidents/media", files={"file": ("v.mp4", MP4, "video/mp4")})
    assert r.status_code == 502 and "not uploaded" in r.json()["detail"]


def test_media_upload_requires_permission(fake_db, as_user):
    assert as_user(CITIZEN).post("/api/v1/incidents/media", files={"file": ("a.png", PNG, "image/png")}).status_code == 403


# --------------------------------------------------------------------------- geo
def test_reverse_geocode_uses_canonical_area(fake_db, as_user, monkeypatch):
    from app.services.geo import geocode_service

    monkeypatch.setattr(geocode_service, "_nominatim", lambda path, params: {"address": {"postcode": "15000", "road": "Jalan Sultanah"}})
    body = as_user(OFFICER).get("/api/v1/geo/reverse", params={"lat": 6.125, "lng": 102.238}).json()
    assert body["status"] == "resolved"
    assert (body["state"], body["district"], body["zone"], body["administrative_area_id"]) == ("Kelantan", "Kota Bharu", "0302", AREA_ID)
    assert body["postcode"] == "15000"


def test_reverse_geocode_outside_malaysia_is_unresolved(fake_db, as_user, monkeypatch):
    from app.services.geo import geocode_service

    monkeypatch.setattr(geocode_service, "_nominatim", lambda *a: None)
    body = as_user(OFFICER).get("/api/v1/geo/reverse", params={"lat": 35.0, "lng": 139.0}).json()
    assert body["status"] == "unresolved" and body["district"] is None


def test_reverse_geocode_no_postcode_is_partial(fake_db, as_user, monkeypatch):
    from app.services.geo import geocode_service

    monkeypatch.setattr(geocode_service, "_nominatim", lambda *a: None)
    body = as_user(OFFICER).get("/api/v1/geo/reverse", params={"lat": 6.125, "lng": 102.238}).json()
    assert body["status"] == "partial" and body["district"] == "Kota Bharu" and body["postcode"] is None


def test_forward_geocode_district_centroid(fake_db, as_user):
    body = as_user(OFFICER).get("/api/v1/geo/forward", params={"state": "Kelantan", "district": "Kota Bharu"}).json()
    assert body["status"] == "resolved" and body["lat"] == 6.13 and body["lng"] == 102.25


def test_forward_geocode_postcode_outside_selected_district_is_ambiguous(fake_db, as_user, monkeypatch):
    from app.services.geo import geocode_service

    fake_db.tables["administrative_areas"].append({
        "id": "other", "state": "Kelantan", "district": "Bachok", "district_code": "0301", "population": 1,
        "centroid_lat": 6.0, "centroid_lng": 102.4,
        "geometry": {"type": "Polygon", "coordinates": [[[102.35, 5.95], [102.45, 5.95], [102.45, 6.05], [102.35, 6.05], [102.35, 5.95]]]},
    })
    from app.services.geo import administrative_area_service as aas

    aas.clear_area_cache()
    monkeypatch.setattr(geocode_service, "_nominatim", lambda path, params: [{"lat": "6.0", "lon": "102.4"}])
    body = as_user(OFFICER).get("/api/v1/geo/forward", params={"state": "Kelantan", "district": "Kota Bharu", "postcode": "16300"}).json()
    assert body["status"] == "ambiguous" and body["lat"] is None
    assert body["candidates"][0]["district"] == "Bachok"


# --------------------------------------------------------------------------- GIS
def test_gis_normalisation_drops_invalid_geometry():
    from app.services.geo.gis_layer_service import LAYERS, normalise_features

    payload = {"features": [
        {"attributes": {"fid": 1, "nama_balai_bomba_dan_penyelamat": " BBP Dengkil ", "negeri": "Selangor",
                        "jumlah_keanggotaan": 42, "unlisted_field": "x"}, "geometry": {"x": 101.73, "y": 2.81}},
        {"attributes": {"fid": 2}, "geometry": {"x": 0, "y": 0}},
        {"attributes": {"fid": 3}, "geometry": {}},
    ]}
    feats, invalid = normalise_features(LAYERS["fire_stations"], payload)
    assert invalid == 2 and len(feats) == 1
    assert feats[0]["name"] == "BBP Dengkil" and feats[0]["attributes"]["personnel_total"] == 42
    assert "unlisted_field" not in str(feats[0])


def test_gis_layer_unavailable_is_reported(as_user, monkeypatch):
    import httpx

    from app.services.geo import gis_layer_service

    gis_layer_service._cache.clear()

    def boom(*a, **k):
        raise httpx.ConnectError("down")

    monkeypatch.setattr(gis_layer_service.httpx, "get", boom)
    body = as_user(OFFICER).get("/api/v1/geo/layers/fire_stations").json()
    assert body["status"] == "unavailable" and body["features"] == []
    assert as_user(OFFICER).get("/api/v1/geo/layers/nope").status_code == 404


# --------------------------------------------------------------------------- pagination
def _many_incidents(db, n):
    base = db.tables["incidents"][0]
    db.tables["incidents"] = [
        {**base, "id": f"00000000-0000-4000-8000-{i:012d}", "display_id": f"INC-2026-{i:03d}",
         "occurred_at": f"2026-10-{(i % 9) + 1:02d}T00:00:00+00:00", "status": "Archived" if i == 0 else "Verified"}
        for i in range(n)
    ]


def test_incident_pagination_slices_and_totals(fake_db, as_user):
    _many_incidents(fake_db, 23)
    c = as_user(OFFICER)
    seen = []
    for off in (0, 10, 20):
        page = c.get("/api/v1/incidents", params={"paginated": True, "limit": 10, "offset": off}).json()
        assert page["total"] == 22  # archived excluded
        seen += [i["id"] for i in page["items"]]
    assert len(seen) == 22 and len(set(seen)) == 22  # no skips / duplicates
    empty = c.get("/api/v1/incidents", params={"paginated": True, "limit": 10, "offset": 50}).json()
    assert empty["items"] == [] and empty["total"] == 22
    legacy = c.get("/api/v1/incidents").json()
    assert isinstance(legacy, list) and len(legacy) == 22  # mobile contract unchanged


def test_pagination_respects_filters(fake_db, as_user):
    _many_incidents(fake_db, 6)
    fake_db.tables["incidents"][1]["severity"] = "Critical"
    page = as_user(OFFICER).get("/api/v1/incidents", params={"paginated": True, "severity": "Critical"}).json()
    assert page["total"] == 1 and page["items"][0]["severity"] == "Critical"


def test_pagination_limit_bounds(fake_db, as_user):
    c = as_user(OFFICER)
    assert c.get("/api/v1/incidents", params={"paginated": True, "limit": 0}).status_code == 422
    assert c.get("/api/v1/incidents", params={"paginated": True, "limit": 500}).status_code == 422
    assert c.get("/api/v1/incidents", params={"paginated": True, "offset": -1}).status_code == 422


def test_users_list_requires_admin(fake_db, as_user):
    assert as_user(OFFICER).get("/api/v1/users").status_code == 403


def test_user_cannot_escalate_own_role(fake_db, as_user):
    r = as_user(OFFICER).patch(f"/api/v1/users/{OFFICER_ID}", json={"role": "NADMA Lead Officer"})
    assert r.status_code == 403


# --------------------------------------------------------------------------- list filters (console pagination)
ADMIN = {"id": "88888888-8888-4888-8888-888888888888", "name": "Admin", "email": "admin@x.my",
         "role": "NADMA Lead Officer", "agency": "NADMA"}


def _announcements(db):
    base = {"target_type": "District", "target_state": "Kelantan", "target_districts": ["Kota Bharu"], "content": "x"}
    db.tables["announcements"] = [
        {**base, "id": "a1", "display_id": "ANN-1", "title": "Flood", "category": "Emergency Alert", "severity": "Critical",
         "active": False, "issued_at": "2026-10-03T00:00:00+00:00"},
        {**base, "id": "a2", "display_id": "ANN-2", "title": "Evac", "category": "Evacuation Order", "severity": "High",
         "active": True, "issued_at": "2026-10-01T00:00:00+00:00"},
        {**base, "id": "a3", "display_id": "ANN-3", "title": "Notice", "category": "Safety Announcement", "severity": "Low",
         "active": True, "issued_at": "2026-10-02T00:00:00+00:00"},
    ]


def test_announcement_page_filters_and_sort(fake_db, as_user):
    _announcements(fake_db)
    c = as_user(OFFICER)
    page = lambda **p: c.get("/api/v1/announcements", params={"paginated": True, **p}).json()  # noqa: E731
    assert [a["id"] for a in page()["items"]] == ["a1", "a3", "a2"]  # latest first
    assert [a["id"] for a in page(sort="active")["items"]] == ["a3", "a2", "a1"]  # active first, then latest
    assert page(category="Evacuation Order")["total"] == 1
    assert page(severity="Critical")["items"][0]["id"] == "a1"
    assert page(active=True, limit=1)["total"] == 2  # counts for header stats use limit=1
    assert c.get("/api/v1/announcements", params={"paginated": True, "sort": "severity"}).status_code == 422
    assert isinstance(c.get("/api/v1/announcements").json(), list)  # legacy (mobile) contract unchanged


def test_request_page_exclude_status(fake_db, as_user):
    _seed_inventory(fake_db)
    fake_db.tables["resource_requests"].append(
        {**fake_db.tables["resource_requests"][0], "id": "R2", "display_id": "REQ-2", "status": "Approved",
         "requested_at": "2026-10-09T00:00:00+00:00"}
    )
    c = as_user(OFFICER)
    history = c.get("/api/v1/resources/requests", params={"paginated": True, "exclude_status": "Pending Approval"}).json()
    pending = c.get("/api/v1/resources/requests", params={"paginated": True, "status": "Pending Approval"}).json()
    assert [r["id"] for r in history["items"]] == ["R2"] and history["total"] == 1
    assert [r["id"] for r in pending["items"]] == ["R1"]


def test_users_page_role_and_exclude_self(fake_db, as_user):
    fake_db.tables["users"] = [
        {"id": ADMIN["id"], "name": "Admin", "email": "admin@x.my", "role": "NADMA Lead Officer", "status": "Active", "agency": "NADMA"},
        {"id": "u2", "name": "Siti", "email": "siti@x.my", "role": "Disaster Management Officer", "status": "Active", "agency": "APM"},
        {"id": "u3", "name": "Bot", "email": "bot@x.my", "role": "System / Sensor Bot", "status": "Active", "agency": "JPS"},
    ]
    c = as_user(ADMIN)
    page = lambda **p: c.get("/api/v1/users", params={"paginated": True, **p}).json()  # noqa: E731
    assert page()["total"] == 3
    assert {u["id"] for u in page(exclude_self=True)["items"]} == {"u2", "u3"}
    assert [u["id"] for u in page(role="System / Sensor Bot")["items"]] == ["u3"]
    assert [u["id"] for u in page(search="apm")["items"]] == ["u2"]  # agency is searchable


# --- verification on creation is decided by the submitter's role -------------
_NEW_INCIDENT = {
    "title": "Flash flood", "type": "Flood", "location": "Jalan Pasar", "state": "Kelantan",
    "district": "Wakaf Che Yeh", "coordinates": [6.13, 102.24],
    "severity": "High", "description": "Water rising", "source": "Citizen Report",
}


def test_officer_report_is_verified_on_creation(fake_db, externals, as_user):
    body = as_user(OFFICER).post("/api/v1/incidents", json=_NEW_INCIDENT).json()
    row = next(r for r in fake_db.tables["incidents"] if r["id"] == body["id"])
    # Even a 999/citizen-channel report logged by an officer is verified by that officer.
    assert row["status"] == "Verified" and row["verified_by_user_id"] == OFFICER["id"]
    # The officer's precise place name is kept; the canonical district is linked from the pin.
    assert row["district"] == "Wakaf Che Yeh" and row["administrative_area_id"] == AREA_ID
    assert body["administrative_district"] == "Kota Bharu"


def test_citizen_report_stays_unverified_even_if_client_claims_verified(fake_db, externals, as_user):
    payload = {**_NEW_INCIDENT, "status": "Verified", "verified_by_user_id": OFFICER["id"]}
    body = as_user(CITIZEN).post("/api/v1/incidents", json=payload).json()
    row = next(r for r in fake_db.tables["incidents"] if r["id"] == body["id"])
    assert row["status"] == "Unverified"
    assert row.get("verified_by_user_id") is None and row.get("verified_at") is None


# --- dashboard sparklines are never synthesised ------------------------------
def test_kpi_trends_use_hourly_buckets_for_a_single_day_burst(fake_db, as_user):
    from app.core.cache import clear_cache

    clear_cache()
    fake_db.tables["incidents"] = [
        {"id": "a", "occurred_at": "2026-08-01T02:00:00+00:00", "affected_population": 100, "field_verification": {}},
        {"id": "b", "occurred_at": "2026-08-01T05:00:00+00:00", "affected_population": 999,
         "field_verification": {"affected_population": "unknown"}},
    ]
    fake_db.tables["missions"] = []
    # "a" was first reported at 60 and revised to 100 two hours later.
    fake_db.tables["incident_impact_snapshots"] = [
        {"incident_id": "a", "affected_population": 60, "recorded_at": "2026-08-01T02:05:00+00:00"},
        {"incident_id": "a", "affected_population": 100, "recorded_at": "2026-08-01T04:10:00+00:00"},
    ]
    body = as_user(OFFICER).get("/api/v1/analytics/kpi-trends").json()
    assert body["bucket"] == "hour" and len(body["labels"]) == 12
    assert body["is_current_window"] is False  # nothing recent: window labelled, not padded
    assert body["labels"][-1] == "01 Aug 13:00"  # 05:00 UTC = 13:00 MYT
    assert body["incidents"][8] == 1 and body["incidents"][11] == 1 and sum(body["incidents"]) == 2
    # cumulative, following the snapshot history; the unknown figure is excluded
    assert body["population"] == [0] * 8 + [60, 60, 100, 100]
    assert body["missions"] == [0] * 12  # no synthetic build-up curve


def test_kpi_trends_use_daily_buckets_when_spread_out(fake_db, as_user):
    from app.core.cache import clear_cache

    clear_cache()
    fake_db.tables["incidents"] = [
        {"id": "a", "occurred_at": "2026-07-29T02:00:00+00:00", "affected_population": 10, "field_verification": {}},
        {"id": "b", "occurred_at": "2026-08-01T05:00:00+00:00", "affected_population": 20, "field_verification": {}},
    ]
    fake_db.tables["missions"] = []
    body = as_user(OFFICER).get("/api/v1/analytics/kpi-trends").json()
    assert body["bucket"] == "day" and body["days"][-1] == "2026-08-01"
    assert body["population"] == [0, 0, 0, 10, 10, 10, 30]  # running total, no snapshots → current figure


# --- reports & analytics ------------------------------------------------------
def test_reports_use_only_recorded_figures(fake_db, as_user):
    from app.core.cache import clear_cache

    clear_cache()
    fake_db.tables["disaster_types"] = [{"id": t, "name": t} for t in ("Flood", "Landslide", "Haze", "Drought")]
    fake_db.tables["incidents"] = [
        {"id": "i1", "occurred_at": "2026-03-01T00:00:00+00:00", "resolved_at": "2026-03-01T06:00:00+00:00",
         "status": "Resolved", "state": "Wilayah Persekutuan Kuala Lumpur", "district": "Kepong", "severity": "High",
         "affected_population": 50, "field_verification": {}, "disaster_types": {"name": "Flood"}},
        {"id": "i2", "occurred_at": "2026-03-02T00:00:00+00:00", "status": "Verified", "state": "W.P. Kuala Lumpur",
         "district": "Kepong", "severity": None, "affected_population": 0,
         "field_verification": {"affected_population": "unknown"}, "disaster_types": {"name": "Flood"}},
        {"id": "i3", "occurred_at": "2025-03-02T00:00:00+00:00", "status": "Verified", "state": "Pahang",
         "district": "Temerloh", "severity": "Low", "affected_population": 5, "field_verification": {},
         "disaster_types": {"name": "Haze"}},
    ]
    fake_db.tables["missions"] = [{"id": "m1", "incident_id": "i1", "mission_assignments": [
        {"team_id": "t1", "assigned_at": "2026-03-01T00:30:00+00:00", "rescue_teams": {"agency": "BOMBA"}},
        {"team_id": "t1", "assigned_at": "2026-03-01T02:00:00+00:00", "rescue_teams": {"agency": "BOMBA"}},
    ]}]
    c = as_user(OFFICER)

    types = c.get("/api/v1/analytics/disaster-types?year=2026").json()
    assert [t["name"] for t in types][:1] == ["Flood"] and types[0]["value"] == 2 and types[0]["percent"] == 100.0
    assert {t["name"] for t in types} == {"Flood", "Landslide", "Haze", "Drought"}  # every type listed

    agencies = {a["agency"]: a for a in c.get("/api/v1/analytics/agency-response-times").json()}
    assert agencies["BOMBA"]["avg_mins"] == 30 and agencies["BOMBA"]["samples"] == 1  # first assignment only
    assert agencies["APM"]["avg_mins"] is None  # no measurements -> null, not a nominal value

    summary = c.get("/api/v1/analytics/summary?year=2026").json()
    assert summary["total_incidents"] == 2 and summary["resolution_rate"] == 50
    assert summary["total_affected_reported"] == 50
    assert summary["avg_response_time_min"] == 30
    assert summary["incident_trend_pct"] == 100.0  # 2 vs 1 in 2025
    assert summary["response_time_delta_min"] is None  # no 2025 measurements

    states = {s["state"]: s for s in c.get("/api/v1/analytics/state-heatmap?year=2026").json()}
    kl = states["W.P. Kuala Lumpur"]  # both spellings merged
    assert kl["count"] == 2 and kl["resolved_pct"] == 50.0 and kl["avg_resolution_hours"] == 6.0
    assert kl["affected_population"] == 50 and kl["severity"] == "High"
    assert states["Pahang"]["count"] == 0 and states["Pahang"]["resolved_pct"] is None


# --- depot replenishment -------------------------------------------------------
def test_replenishment_adds_stock_only_when_received(fake_db, as_user):
    _seed_inventory(fake_db)
    fake_db.tables["resource_types"].append({"id": "RT2", "name": "Tarp", "unit": "pcs"})
    fake_db.tables["resource_requests"] = [{
        "id": "R9", "display_id": "REQ-9", "resource_type_id": "RT2", "warehouse_id": "W1",
        "quantity_requested": 30, "status": "Pending Approval", "district": "Kota Bharu",
        "justification": "restock", "request_type": "replenishment", "urgency": "High", "agency": "NADMA",
        "requested_by_user_id": OFFICER_ID, "requested_at": "2026-10-10T00:00:00+00:00",
    }]
    c = as_user(OFFICER)
    stock = lambda: [r["stock_level"] for r in fake_db.tables["warehouse_inventory"] if r["resource_type_id"] == "RT2"]  # noqa: E731

    assert c.post("/api/v1/resources/requests/R9/approve").json()["status"] == "Approved"
    assert stock() == []  # approval places the order; nothing has arrived
    body = c.patch("/api/v1/resources/requests/R9/status", params={"status": "Dispatched"}).json()
    assert body["status"] == "Dispatched" and body["request_type"] == "replenishment"
    assert stock() == []
    body = c.patch("/api/v1/resources/requests/R9/status", params={"status": "Delivered"}).json()
    assert body["status"] == "Delivered" and body["delivered_at"]
    new_row = next(r for r in fake_db.tables["warehouse_inventory"] if r["resource_type_id"] == "RT2")
    assert new_row["stock_level"] == 30 and "status" not in new_row  # generated column not written
    assert c.patch("/api/v1/resources/requests/R9/status", params={"status": "Delivered"}).status_code == 409
    assert stock() == [30]  # never added twice


def test_requisition_deducts_on_approval_and_needs_an_incident(fake_db, as_user):
    _seed_inventory(fake_db)
    c = as_user(OFFICER)
    base = {"agency": "APM", "district": "Kota Bharu", "resource_type_id": "RT1", "warehouse_id": "W1",
            "quantity_requested": 5, "urgency": "High", "justification": "x", "request_type": "requisition"}
    assert c.post("/api/v1/resources/requests", json=base).status_code == 422  # no incident
    assert c.post("/api/v1/resources/requests", json={**base, "request_type": "replenishment", "warehouse_id": None}).status_code == 422
    created = c.post("/api/v1/resources/requests", json={**base, "incident_id": INCIDENT_ID}).json()
    assert created["request_type"] == "requisition"
    c.post(f"/api/v1/resources/requests/{created['id']}/approve")
    assert fake_db.tables["warehouse_inventory"][0]["stock_level"] == 35  # reserved on approval
    c.patch(f"/api/v1/resources/requests/{created['id']}/status", params={"status": "Dispatched"})
    c.patch(f"/api/v1/resources/requests/{created['id']}/status", params={"status": "Delivered"})
    assert fake_db.tables["warehouse_inventory"][0]["stock_level"] == 35  # delivery does not touch depot stock


def test_requisition_steps_are_logged_on_the_incident_with_the_officer(fake_db, as_user):
    _seed_inventory(fake_db)
    c = as_user(OFFICER)
    base = {"agency": "APM", "district": "Kota Bharu", "resource_type_id": "RT1", "warehouse_id": "W1",
            "quantity_requested": 5, "urgency": "High", "justification": "x", "request_type": "requisition",
            "incident_id": INCIDENT_ID}
    done = c.post("/api/v1/resources/requests", json=base).json()
    c.post(f"/api/v1/resources/requests/{done['id']}/approve")
    c.patch(f"/api/v1/resources/requests/{done['id']}/status", params={"status": "Dispatched"})
    c.patch(f"/api/v1/resources/requests/{done['id']}/status", params={"status": "Delivered"})
    refused = c.post("/api/v1/resources/requests", json=base).json()
    c.post(f"/api/v1/resources/requests/{refused['id']}/reject", json={"rejection_reason": "Duplicate"})

    logs = [r for r in fake_db.tables["incident_logs"] if r["action"].startswith("Resource")]
    assert [r["action"] for r in logs] == [
        "Resource Requested", "Resource Allocated", "Resource Dispatched", "Resource Delivered",
        "Resource Requested", "Resource Rejected",
    ]
    assert all(r["incident_id"] == INCIDENT_ID and r["actor_user_id"] == OFFICER_ID for r in logs)
    assert all(r["actor_name_snapshot"] == "Officer A" for r in logs)
    assert done["display_id"] in logs[0]["detail"] and "Duplicate" in logs[-1]["detail"]
    # Depot replenishments have no incident: nothing goes on an incident timeline.
    fake_db.tables["incident_logs"].clear()
    c.post("/api/v1/resources/requests", json={**base, "incident_id": None, "request_type": "replenishment"})
    assert fake_db.tables["incident_logs"] == []


def test_request_without_depot_lists_depots_and_is_approved_from_the_chosen_one(fake_db, as_user):
    _seed_inventory(fake_db)
    fake_db.tables["resource_requests"][0]["warehouse_id"] = None  # R1: 60 packs, no depot
    c = as_user(OFFICER)
    rec = c.get("/api/v1/resources/requests/R1/recommendation").json()
    assert rec["decision"] == "choose_depot"
    assert [a["warehouse_id"] for a in rec["alternatives"]] == ["W2", "W1"]  # W2 covers all 60
    assert not any("get_inventory" in x for x in rec["constraints"])
    assert c.post("/api/v1/resources/requests/R1/approve").status_code == 422  # still no depot
    body = c.post("/api/v1/resources/requests/R1/approve", json={"warehouse_id": "W2"}).json()
    assert body["status"] == "Approved" and body["warehouse_id"] == "W2"
    w2 = next(r for r in fake_db.tables["warehouse_inventory"] if r["warehouse_id"] == "W2")
    assert w2["stock_level"] == 240


def test_approval_records_time_and_lists_keep_flow_fields(fake_db, as_user):
    _seed_inventory(fake_db)
    fake_db.tables["resource_requests"][0]["warehouse_id"] = "W2"  # 300 in stock covers R1's 60
    c = as_user(OFFICER)
    body = c.post("/api/v1/resources/requests/R1/approve").json()
    assert body["status"] == "Approved" and body["approved_at"]
    page = c.get("/api/v1/resources/requests", params={"paginated": True, "exclude_status": "Pending Approval"}).json()
    row = next(r for r in page["items"] if r["id"] == "R1")
    # list rows carry the same flow fields as single-request responses
    assert row["approved_at"] == body["approved_at"]
    assert row["request_type"] == "requisition" and row["warehouse_name"] == "KT Depot"


def test_incident_page_is_in_triage_order(fake_db, as_user):
    _many_incidents(fake_db, 6)
    rows = [r for r in fake_db.tables["incidents"] if r.get("status") != "Archived"][:5]
    for r, (sev, st) in zip(rows, [("High", "Responding"), ("Critical", "Responding"), ("Low", "Unverified"),
                                   ("Critical", "Unverified"), ("High", "Unverified")]):
        r["severity"], r["status"] = sev, st
    page = as_user(OFFICER).get("/api/v1/incidents", params={"paginated": True, "limit": 10}).json()
    order = [(i["severity"], i["status"]) for i in page["items"]][:5]
    # Critical first, and within a severity the unverified ones before responding ones
    assert order == [("Critical", "Unverified"), ("Critical", "Responding"), ("High", "Unverified"),
                     ("High", "Responding"), ("Low", "Unverified")]


# --------------------------------------------------------------------------- broadcast drafting
def test_broadcast_draft_uses_template_without_ai_and_never_publishes(fake_db, as_user, externals):
    from agent.config.settings import agent_settings
    from app.services.announcement import draft_service

    agent_settings.GEMINI_API_KEY = ""
    draft_service.clear_draft_cache()
    fake_db.tables.setdefault("announcements", [])
    before = len(fake_db.tables["announcements"])
    res = as_user(OFFICER).post("/api/v1/announcements/draft", json={
        "title": "Haze alert for Kota Bharu", "category": "Safety Announcement", "severity": "High",
        "target_state": "Kelantan", "target_districts": ["Kota Bharu"],
    })
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["source"] == "template" and "template" in body["reason"]
    assert "N95" in body["content"] and "Kota Bharu, Kelantan" in body["content"] and "999" in body["content"]
    assert len(fake_db.tables["announcements"]) == before  # drafting publishes nothing
    assert as_user(CITIZEN).post("/api/v1/announcements/draft", json={"title": "x" * 5}).status_code == 403


def test_broadcast_draft_ai_is_cached(fake_db, as_user, externals, monkeypatch):
    from agent.models import llm
    from app.services.announcement import draft_service

    draft_service.clear_draft_cache()
    calls = []

    def fake(prompt, schema, **_):
        calls.append(prompt)
        return schema.model_validate({"content": "Evacuate low-lying Kota Bharu now. In an emergency call 999."})

    monkeypatch.setattr(llm, "generate_structured", fake)
    payload = {"title": "Flood evacuation Kota Bharu", "category": "Evacuation Order", "severity": "Critical",
               "target_state": "Kelantan", "target_districts": ["Kota Bharu"]}
    first = as_user(OFFICER).post("/api/v1/announcements/draft", json=payload).json()
    again = as_user(OFFICER).post("/api/v1/announcements/draft", json=payload).json()
    assert first["source"] == "llm" and again.get("cached") is True and len(calls) == 1
    assert "Flood at Kampung Sireh" in calls[0]  # the active incident in the district is given as a fact
    draft_service.clear_draft_cache()


def test_officer_phone_number_is_required_but_status_edits_still_work():
    from pydantic import ValidationError

    from app.models.user import UserCreate, UserUpdate

    base = {"name": "A", "email": "a@example.test", "agency": "NADMA", "role": "Disaster Management Officer"}
    for bad in ({}, {"phone_number": ""}, {"phone_number": "123"}):
        with pytest.raises(ValidationError):
            UserCreate(**base, **bad)
    assert UserCreate(**base, phone_number=" +60-12-345 6789 ").phone_number == "+60-12-345 6789"
    with pytest.raises(ValidationError):
        UserUpdate(phone_number="")
    assert UserUpdate(status="Inactive").phone_number is None  # accounts without a number stay manageable
