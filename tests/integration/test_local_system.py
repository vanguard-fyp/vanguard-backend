"""Opt-in contracts against the running API, real Auth and real Postgres."""

import json
import os
import uuid
from pathlib import Path
from urllib.parse import urlparse

import httpx
import psycopg
import pytest
from supabase import create_client

if os.environ.get("RUN_LOCAL_INTEGRATION") != "1":
    pytest.skip("Set RUN_LOCAL_INTEGRATION=1 with the isolated local stack running", allow_module_level=True)

ARTIFACTS = Path(__file__).resolve().parents[3] / "doc/implementation-2026-10-27"
STATUS = json.loads((ARTIFACTS / "local-status.private.json").read_text(encoding="utf-8-sig"))
ACCOUNTS = json.loads((ARTIFACTS / "accounts.private.json").read_text())
assert urlparse(STATUS["DB_URL"]).hostname in {"localhost", "127.0.0.1"}
assert urlparse(STATUS["DB_URL"]).port == 54322
API = "http://127.0.0.1:8010/api/v1"


@pytest.fixture(scope="module")
def world():
    admin = create_client(STATUS["API_URL"], STATUS["SERVICE_ROLE_KEY"])
    clients, tokens = {}, {}
    for name, account in ACCOUNTS.items():
        client = create_client(STATUS["API_URL"], STATUS["ANON_KEY"])
        session = client.auth.sign_in_with_password({"email": account["email"], "password": account["password"]})
        clients[name], tokens[name] = client, session.session.access_token
    return admin, clients, tokens


def request(method, path, token=None, **kwargs):
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    return httpx.request(method, API + path, headers=headers, timeout=120, **kwargs)


def submit(token=None, **changes):
    body = {"request_type": "Rescue", "description": "Integration SOS " + uuid.uuid4().hex,
            "location": "Integration location", "lat": 6.12, "lng": 102.24,
            "people_affected": 1, "reporter_contact": "+60100000001"}
    body.update(changes)
    response = request("POST", "/incidents/assistance-requests", token, json=body)
    assert response.status_code == 201, response.text
    return response.json()


def test_guest_creation_and_signed_in_ownership_persist(world):
    admin, _, tokens = world
    guest = submit()
    own = submit(tokens["citizen_a"], reported_by_user_id=ACCOUNTS["citizen_b"]["id"])
    rows = admin.table("assistance_requests").select("id,reported_by_user_id").in_("id", [guest["id"], own["id"]]).execute().data
    owners = {row["id"]: row["reported_by_user_id"] for row in rows}
    assert owners == {guest["id"]: None, own["id"]: ACCOUNTS["citizen_a"]["id"]}


def test_history_ignores_shared_contact_and_guest_records(world):
    _, _, tokens = world
    guest = submit()
    own = submit(tokens["citizen_a"])
    other = submit(tokens["citizen_b"])
    response = request("GET", "/incidents/assistance-requests?reporter_contact=anonymous", tokens["citizen_a"])
    assert response.status_code == 200, response.text
    ids = {row["id"] for row in response.json()}
    assert own["id"] in ids and not ids.intersection({guest["id"], other["id"]})
    queue = request("GET", "/incidents/assistance-requests", tokens["officer"])
    assert queue.status_code == 200, queue.text
    assert {guest["id"], own["id"], other["id"]} <= {row["id"] for row in queue.json()}


@pytest.mark.parametrize("authorization", [None, "Bearer invalid", "invalid"])
def test_private_history_rejects_missing_and_invalid_credentials(authorization):
    response = httpx.get(API + "/incidents/assistance-requests", headers={"Authorization": authorization} if authorization else {}, timeout=30)
    assert response.status_code == 401, response.text


@pytest.mark.parametrize("authorization", ["Bearer invalid", "invalid"])
def test_invalid_token_sos_is_filed_unlinked(authorization):
    # A call for help is never refused over a stale sign-in; it is stored
    # without an account link, so no one can attach it to another account.
    response = httpx.post(API + "/incidents/assistance-requests", headers={"Authorization": authorization},
                          json={"description": "Invalid token", "location": "Test", "coordinates": [6.12, 102.24]}, timeout=30)
    assert response.status_code == 201, response.text
    assert response.json().get("reporter_user_id") is None


def test_actual_rls_and_role_guard(world):
    _, clients, tokens = world
    own, other = submit(tokens["citizen_a"]), submit(tokens["citizen_b"])
    rows = clients["citizen_a"].table("assistance_requests").select("id").in_("id", [own["id"], other["id"]]).execute().data
    assert [row["id"] for row in rows] == [own["id"]]
    anonymous = create_client(STATUS["API_URL"], STATUS["ANON_KEY"])
    with pytest.raises(Exception):
        anonymous.table("assistance_requests").select("id").execute()
    with pytest.raises(Exception):
        clients["citizen_a"].table("assistance_requests").update({"status": "Resolved"}).eq("id", own["id"]).execute()
    with pytest.raises(Exception):
        clients["citizen_a"].table("users").update({"role": "NADMA Lead Officer"}).eq("id", ACCOUNTS["citizen_a"]["id"]).execute()
    with pytest.raises(Exception):
        clients["citizen_a"].table("users").update({"name": "Forged"}).eq("id", ACCOUNTS["citizen_b"]["id"]).execute()


def test_client_profile_edit_cannot_promote_its_authority(world):
    admin, clients, tokens = world
    user_id = ACCOUNTS["citizen_a"]["id"]
    original = admin.table("users").select("name,role,status").eq("id", user_id).single().execute().data
    try:
        updated = clients["citizen_a"].table("users").update({"name": "Integration citizen profile"}).eq("id", user_id).execute().data
        assert updated and updated[0]["name"] == "Integration citizen profile"
        clients["citizen_a"].auth.update_user({"data": {"role": "NADMA Lead Officer"}})
        response = request("GET", "/auth/me", tokens["citizen_a"])
        assert response.status_code == 200 and response.json()["role"] == "Citizen Reporter", response.text
        own = submit(tokens["citizen_a"])
        other = submit(tokens["citizen_b"])
        history = request("GET", "/incidents/assistance-requests", tokens["citizen_a"])
        assert history.status_code == 200, history.text
        ids = {row["id"] for row in history.json()}
        assert own["id"] in ids and other["id"] not in ids
    finally:
        clients["citizen_a"].auth.update_user({"data": {"role": "Citizen Reporter"}})
        admin.table("users").update({"name": original["name"]}).eq("id", user_id).execute()
    stored = admin.table("users").select("role,status").eq("id", user_id).single().execute().data
    assert stored == {"role": original["role"], "status": original["status"]}


def test_status_lifecycle_is_visible_to_mobile_and_persists(world):
    admin, _, tokens = world
    own = submit(tokens["citizen_a"])
    path = f"/incidents/assistance-requests/{own['id']}/status"
    assert request("PATCH", path, tokens["citizen_b"], json={"status": "Cancelled"}).status_code == 404
    assert request("PATCH", path, json={"status": "Cancelled"}).status_code == 401
    assert request("PATCH", path, tokens["officer"], json={"status": "Dispatched"}).status_code == 409
    assert request("PATCH", path, tokens["officer"], json={"status": "Acknowledged"}).status_code == 200
    assert request("PATCH", path, tokens["officer"], json={"status": "Dispatched"}).status_code == 200
    assert request("PATCH", path, tokens["citizen_a"], json={"status": "Cancelled"}).status_code == 403
    assert request("PATCH", path, tokens["officer"], json={"status": "Resolved"}).status_code == 200
    assert request("PATCH", path, tokens["officer"], json={"status": "Pending"}).status_code == 409
    assert request("PATCH", path, tokens["officer"], json={"status": "Resolved"}).status_code == 200
    visible = request("GET", "/incidents/assistance-requests", tokens["citizen_a"]).json()
    assert next(row for row in visible if row["id"] == own["id"])["status"] == "Resolved"
    assert admin.table("assistance_requests").select("status").eq("id", own["id"]).single().execute().data["status"] == "Resolved"


def test_owner_cancellation_and_guest_officer_handling(world):
    _, _, tokens = world
    own = submit(tokens["citizen_a"])
    assert request("PATCH", f"/incidents/assistance-requests/{own['id']}/status", tokens["citizen_a"], json={"status": "Cancelled"}).status_code == 200
    guest = submit()
    assert request("PATCH", f"/incidents/assistance-requests/{guest['id']}/status", tokens["officer"], json={"status": "Cancelled", "closure_reason": "Duplicate report"}).status_code == 200


def test_real_web_login_and_role_rejection(world):
    account = ACCOUNTS["lead"]
    response = request("POST", "/auth/login", json={"email": account["email"], "password": account["password"]})
    assert response.status_code == 200, response.text
    me = request("GET", "/auth/me", response.json()["access_token"])
    assert me.status_code == 200 and me.json()["role"] == "NADMA Lead Officer"
    citizen = ACCOUNTS["citizen_a"]
    assert request("POST", "/auth/login", json={"email": citizen["email"], "password": citizen["password"]}).status_code == 403


def test_web_session_checks_current_account_status(world):
    admin, _, _ = world
    account = ACCOUNTS["officer"]
    signed = request("POST", "/auth/login", json={"email": account["email"], "password": account["password"]})
    assert signed.status_code == 200, signed.text
    token = signed.json()["access_token"]
    refreshed = request("POST", "/auth/refresh", json={"refresh_token": signed.json()["refresh_token"]})
    assert refreshed.status_code == 200, refreshed.text
    assert request("GET", "/auth/me", refreshed.json()["access_token"]).json()["id"] == account["id"]
    try:
        admin.table("users").update({"status": "Inactive"}).eq("id", account["id"]).execute()
        assert request("GET", "/auth/me", token).status_code == 403
        assert request("GET", "/incidents/assistance-requests", token).status_code == 403
        assert request("POST", "/auth/refresh", json={"refresh_token": signed.json()["refresh_token"]}).status_code == 403
    finally:
        admin.table("users").update({"status": "Active"}).eq("id", account["id"]).execute()
    assert request("GET", "/auth/me", token).status_code == 200


@pytest.fixture(scope="module")
def operations(world):
    admin, _, tokens = world
    suffix = uuid.uuid4().hex[:8]
    disaster = admin.table("disaster_types").select("id").eq("name", "Flood").execute().data
    if not disaster:
        admin.table("disaster_types").insert({"display_id": "DT-INT-" + suffix, "name": "Flood"}).execute()
    area = admin.table("administrative_areas").select("id").eq("state", "Kelantan").eq("district", "Kota Bharu").execute().data
    if not area:
        admin.table("administrative_areas").insert({"state": "Kelantan", "district": "Kota Bharu", "state_code": "03", "district_code": "0302",
            "population": 1000, "population_year": 2024, "centroid_lat": 6.13, "centroid_lng": 102.25,
            "geometry": {"type": "Polygon", "coordinates": [[[102.20,6.08],[102.30,6.08],[102.30,6.18],[102.20,6.18],[102.20,6.08]]]},
            "bbox": [102.20,6.08,102.30,6.18]}).execute()
    incident = request("POST", "/incidents", tokens["officer"], json={
        "title": "Integration flood " + suffix, "type": "Flood", "location": "Integration location", "state": "Kelantan", "district": "Kota Bharu",
        "coordinates": [6.125,102.238], "severity": "High", "disaster_level": "Level 2: State", "description": "Integration workflow",
        "affected_population": 0, "field_verification": {"affected_population": "unknown"},
    })
    assert incident.status_code == 201, incident.text
    warehouse = request("POST", "/warehouses", tokens["officer"], json={"name": "Integration depot " + suffix,
        "state": "Kelantan", "district": "Kota Bharu", "full_address": "Integration depot", "lat": 6.12, "lng": 102.24, "contact_number": "+60100000001"})
    assert warehouse.status_code == 201, warehouse.text
    inventory = request("POST", "/resources/inventory", tokens["officer"], json={"name": "Integration water " + suffix,
        "category": "Food", "unit": "bottles", "stock_level": 40, "min_threshold": 10, "warehouse_id": warehouse.json()["id"]})
    assert inventory.status_code == 201, inventory.text
    return {"incident": incident.json(), "warehouse": warehouse.json(), "inventory": inventory.json()}


def test_generated_ids_and_population_truth_survive_real_storage(world, operations):
    admin, _, tokens = world
    incident = operations["incident"]
    uuid.UUID(incident["id"])
    assert incident["display_id"].startswith("INC-")
    assert operations["inventory"]["display_id"]
    def overlay():
        response = request("GET", "/incidents/affected-areas")
        assert response.status_code == 200, response.text
        return next(row for row in response.json() if row["id"] == "area-" + incident["id"])
    assert overlay()["affected_population"] is None
    admin.table("incidents").update({"affected_population": 0, "field_verification": {"affected_population": "verified"}}).eq("id", incident["id"]).execute()
    assert overlay()["affected_population"] == 0
    admin.table("incidents").update({"affected_population": 17, "field_verification": {"affected_population": "disputed"}}).eq("id", incident["id"]).execute()
    assert overlay()["affected_population"] == 17 and overlay()["field_verification"]["affected_population"] == "disputed"


def test_resource_request_stock_changes_reconcile_with_database(world, operations):
    admin, _, tokens = world
    inventory = operations["inventory"]
    request_body = {"agency": "APM", "district": "Kota Bharu", "resource_type_id": inventory["resource_type_id"],
        "warehouse_id": operations["warehouse"]["id"], "incident_id": operations["incident"]["id"],
        "quantity_requested": 5, "unit": "bottles", "urgency": "High", "justification": "Integration supplies", "request_type": "requisition"}
    created = request("POST", "/resources/requests", tokens["officer"], json=request_body)
    assert created.status_code == 201, created.text
    row = created.json()
    assert row["display_id"].startswith("REQ-")
    approved = request("POST", f"/resources/requests/{row['id']}/approve", tokens["officer"], json={})
    assert approved.status_code == 200, approved.text
    stock = lambda: admin.table("warehouse_inventory").select("stock_level").eq("id", inventory["id"]).single().execute().data["stock_level"]
    assert stock() == 35
    for status in ["Dispatched", "Delivered"]:
        updated = request("PATCH", f"/resources/requests/{row['id']}/status?status={status}", tokens["officer"])
        assert updated.status_code == 200 and updated.json()["status"] == status, updated.text
    assert stock() == 35


@pytest.mark.parametrize("kind,signature", [("csv", None), ("state-summary-csv", None), ("pdf", b"%PDF-"), ("excel", b"PK")])
def test_live_analytics_exports(world, operations, kind, signature):
    response = request("GET", f"/analytics/export/{kind}?year=2026", world[2]["officer"])
    assert response.status_code == 200, response.text
    assert response.content.startswith(signature) if signature else len(response.content) > 100


def test_live_page_data_operations(world, operations):
    for path in ["/incidents", "/missions", "/missions/teams", "/resources/inventory", "/resources/requests", "/warehouses",
                 "/announcements", "/users", "/analytics/summary", "/analytics/kpi-trends", "/analytics/team-capacity",
                 "/analytics/resource-utilization", "/analytics/monthly-trends", "/analytics/state-heatmap"]:
        response = request("GET", path, world[2]["lead"])
        assert response.status_code == 200, (path, response.text)


def test_dispatch_replay_sos_closure_and_incident_resolution_reconcile(world, operations):
    admin, _, tokens = world
    team = request("POST", "/missions/teams", tokens["lead"], json={
        "name": "Integration squad " + uuid.uuid4().hex[:8], "agency": "APM", "personnel_count": 10,
        "vehicles": [], "equipment": [], "current_location": "Integration depot", "coordinates": [6.12, 102.24],
        "status": "Available", "contact_number": "+60100000001", "commander": "Integration commander",
    })
    assert team.status_code == 201, team.text
    body = {"title": "Integration rescue", "incident_id": operations["incident"]["id"], "priority": "High",
            "objective": "Serve multiple integration requests", "teams": [{"team_id": team.json()["id"], "personnel": 3, "source": "officer"}],
            "approval": {"confirmed": False}, "idempotency_key": uuid.uuid4().hex}
    assert request("POST", "/missions", tokens["lead"], json=body).status_code == 403
    body["approval"]["confirmed"] = True
    first = request("POST", "/missions", tokens["lead"], json=body)
    assert first.status_code == 201, first.text
    replay = request("POST", "/missions", tokens["lead"], json=body)
    assert replay.status_code == 201 and replay.json()["id"] == first.json()["id"], replay.text
    mission_id = first.json()["id"]
    assignments = admin.table("mission_assignments").select("*").eq("mission_id", mission_id).execute().data
    assert len(assignments) == 1 and assignments[0]["assigned_personnel"] == 3
    sos = submit(tokens["citizen_a"])
    path = f"/incidents/assistance-requests/{sos['id']}/status"
    for status in ["Acknowledged", "Dispatched", "Resolved"]:
        response = request("PATCH", path, tokens["officer"], json={"status": status, "linkedIncidentId": operations["incident"]["id"]})
        assert response.status_code == 200, response.text
    stored = admin.table("missions").select("status").eq("id", mission_id).single().execute().data
    assert stored["status"] not in {"Completed", "Aborted"}, "Closing one SOS must not close the shared mission"
    completed = request("PATCH", f"/missions/{mission_id}/status?new_status=Completed", tokens["lead"])
    assert completed.status_code == 200, completed.text
    resolved = request("POST", f"/incidents/{operations['incident']['id']}/resolve", tokens["lead"], json={"outcome_notes": "Integration completed"})
    assert resolved.status_code == 200 and resolved.json()["status"] == "Resolved", resolved.text
    assert admin.table("incidents").select("status").eq("id", operations["incident"]["id"]).single().execute().data["status"] == "Resolved"


def test_same_sos_competing_status_changes_use_compare_and_set(world):
    from concurrent.futures import ThreadPoolExecutor
    sos = submit(world[2]["citizen_a"])
    path = f"/incidents/assistance-requests/{sos['id']}/status"
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda status: request("PATCH", path, world[2]["officer"], json={"status": status, "closure_reason": "Duplicate report"}), ["Acknowledged", "Cancelled"]))
    assert all(response.status_code in {200, 409} for response in results)
    stored = world[0].table("assistance_requests").select("status").eq("id", sos["id"]).single().execute().data["status"]
    assert stored in {"Acknowledged", "Cancelled"}
    if stored == "Cancelled":
        assert request("PATCH", path, world[2]["officer"], json={"status": "Acknowledged"}).status_code == 409


@pytest.mark.parametrize("payload", [{"status": "Made up"}, {"status": None}, {}])
def test_status_payload_validation_is_422(world, payload):
    sos = submit()
    response = request("PATCH", f"/incidents/assistance-requests/{sos['id']}/status", world[2]["officer"], json=payload)
    assert response.status_code == 422, response.text


def test_resource_catalog_validation_rejects_unstored_categories(world, operations):
    response = request("POST", "/resources/inventory", world[2]["officer"], json={
        "name": "Invalid category", "category": "Water", "unit": "bottles", "stock_level": 1,
        "min_threshold": 0, "warehouse_id": operations["warehouse"]["id"],
    })
    assert response.status_code == 422, response.text


def test_announcement_directory_and_threshold_writes_persist(world):
    admin, _, tokens = world
    suffix = uuid.uuid4().hex[:8]
    announcement = request("POST", "/announcements", tokens["lead"], json={
        "title": "Integration notice " + suffix, "category": "Safety Announcement", "target_type": "State",
        "target_state": "Kelantan", "severity": "Low", "content": "Disposable local integration notice", "notify_citizens": False,
    })
    assert announcement.status_code == 201, announcement.text
    notice_id = announcement.json()["id"]
    changed = request("PATCH", f"/announcements/{notice_id}", tokens["lead"], json={"content": "Integration notice updated", "active": False})
    assert changed.status_code == 200, changed.text
    assert admin.table("announcements").select("content,active").eq("id", notice_id).single().execute().data == {"content": "Integration notice updated", "active": False}
    assert request("DELETE", f"/announcements/{notice_id}", tokens["lead"]).status_code == 204
    assert admin.table("announcements").select("active").eq("id", notice_id).single().execute().data["active"] is False

    profile = request("POST", "/users", tokens["lead"], json={"name": "Integration directory " + suffix,
        "email": f"directory-{suffix}@example.test", "phone_number": "+60123456789", "agency": "NADMA", "role": "Disaster Management Officer"})
    assert profile.status_code == 201, profile.text
    user_id = profile.json()["id"]
    changed = request("PATCH", f"/users/{user_id}", tokens["lead"], json={"status": "Inactive"})
    assert changed.status_code == 200 and changed.json()["status"] == "Inactive", changed.text
    assert admin.table("users").select("status").eq("id", user_id).single().execute().data["status"] == "Inactive"
    assert request("DELETE", f"/users/{user_id}", tokens["lead"]).status_code == 204
    assert not admin.table("users").select("id").eq("id", user_id).execute().data

    settings = request("GET", "/system/settings", tokens["lead"])
    assert settings.status_code == 200 and settings.json()["storage_available"], settings.text
    setting = settings.json()["items"][0]
    path = "/system/settings/" + setting["key"]
    assert request("PUT", path, tokens["officer"], json={"value": setting["value"]}).status_code == 403
    saved = request("PUT", path, tokens["lead"], json={"value": setting["value"]})
    assert saved.status_code == 200, saved.text
    assert admin.table("system_settings").select("value").eq("key", setting["key"]).single().execute().data["value"] == setting["value"]
    reset = request("DELETE", path, tokens["lead"])
    assert reset.status_code == 200 and reset.json()["is_default"], reset.text


def test_rejected_replenishment_does_not_change_stock(world, operations):
    admin, _, tokens = world
    inventory = operations["inventory"]
    stock = lambda: admin.table("warehouse_inventory").select("stock_level").eq("id", inventory["id"]).single().execute().data["stock_level"]
    before = stock()
    created = request("POST", "/resources/requests", tokens["lead"], json={"agency": "APM", "district": "Kota Bharu",
        "resource_type_id": inventory["resource_type_id"], "warehouse_id": operations["warehouse"]["id"], "quantity_requested": 4,
        "unit": "bottles", "urgency": "High", "justification": "Integration replenishment", "request_type": "replenishment", "supplier": "Integration supplier"})
    assert created.status_code == 201, created.text
    req_id = created.json()["id"]
    rejected = request("POST", f"/resources/requests/{req_id}/reject", tokens["lead"], json={"rejection_reason": "Integration rejection"})
    assert rejected.status_code == 200 and rejected.json()["status"] == "Rejected", rejected.text
    assert stock() == before
    assert request("DELETE", f"/resources/requests/{req_id}", tokens["lead"]).status_code == 204


def test_depot_inventory_and_team_maintenance_persist(world):
    admin, _, tokens = world
    suffix = uuid.uuid4().hex[:8]
    depot = request("POST", "/warehouses", tokens["lead"], json={"name": "Integration temporary depot " + suffix,
        "state": "Kelantan", "district": "Kota Bharu", "full_address": "Integration depot", "lat": 6.12, "lng": 102.24, "contact_number": "+60100000001"})
    assert depot.status_code == 201, depot.text
    depot_id = depot.json()["id"]
    updated = request("PATCH", f"/warehouses/{depot_id}", tokens["lead"], json={"name": "Integration renamed " + suffix})
    assert updated.status_code == 200, updated.text
    assert request("GET", f"/warehouses/{depot_id}", tokens["lead"]).json()["name"] == "Integration renamed " + suffix
    item = request("POST", "/resources/inventory", tokens["lead"], json={"name": "Integration temporary food " + suffix,
        "category": "Food", "unit": "boxes", "warehouse_id": depot_id, "stock_level": 10, "min_threshold": 2})
    assert item.status_code == 201, item.text
    item_id = item.json()["id"]
    patched = request("PATCH", f"/resources/inventory/{item_id}", tokens["lead"], json={"stock_level": 12})
    assert patched.status_code == 200 and patched.json()["stock_level"] == 12, patched.text
    assert admin.table("warehouse_inventory").select("stock_level").eq("id", item_id).single().execute().data["stock_level"] == 12
    assert request("DELETE", f"/resources/inventory/{item_id}", tokens["lead"]).status_code == 204
    assert request("DELETE", f"/warehouses/{depot_id}", tokens["lead"]).status_code == 204
    assert not admin.table("warehouses").select("id").eq("id", depot_id).execute().data
    squad = request("POST", "/missions/teams", tokens["lead"], json={"name": "Integration temporary squad " + suffix,
        "agency": "APM", "personnel_count": 4, "coordinates": [6.12, 102.24], "current_location": "Integration depot", "status": "Available", "commander": "Integration commander"})
    assert squad.status_code == 201, squad.text
    squad_id = squad.json()["id"]
    patched = request("PATCH", f"/missions/teams/{squad_id}", tokens["lead"], json={"personnel_count": 5})
    assert patched.status_code == 200 and patched.json()["personnel_count"] == 5, patched.text
    assert request("DELETE", f"/missions/teams/{squad_id}", tokens["lead"]).status_code == 204
    retired = admin.table("rescue_teams").select("is_active,status,deleted_at").eq("id", squad_id).single().execute().data
    assert retired["is_active"] is False and retired["status"] == "Off Duty" and retired["deleted_at"]


def test_real_media_storage_and_signed_download(world, operations):
    import base64

    image = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aDVkAAAAASUVORK5CYII=")
    uploaded = request("POST", "/incidents/media", world[2]["lead"], files={"file": ("integration.png", image, "image/png")})
    assert uploaded.status_code == 201, uploaded.text
    reference = uploaded.json()["ref"]
    assert reference.startswith("storage://incident_media/")
    object_path = reference.removeprefix("storage://incident_media/")
    with psycopg.connect(STATUS["DB_URL"]) as connection:
        row = connection.execute("SELECT metadata FROM storage.objects WHERE bucket_id = %s AND name = %s", ("incident_media", object_path)).fetchone()
        assert row and int(row[0]["size"]) == len(image)
    incident_id = operations["incident"]["id"]
    updated = request("PATCH", f"/incidents/{incident_id}", world[2]["lead"], json={"media_urls": [reference]})
    assert updated.status_code == 200, updated.text
    media = request("GET", f"/incidents/{incident_id}/media", world[2]["lead"])
    assert media.status_code == 200, media.text
    entry = media.json()[0]
    assert entry["status"] == "available" and entry["expires_in_seconds"] > 0
    assert httpx.get(entry["url"], timeout=30).content == image
    public = httpx.get(STATUS["API_URL"] + "/storage/v1/object/public/incident_media/" + object_path, timeout=30)
    assert public.status_code in {400, 401, 403, 404}

    mobile_path = "integration/" + uuid.uuid4().hex + ".png"
    world[1]["citizen_a"].storage.from_("citizen_reports").upload(mobile_path, image, {"content-type": "image/png"})
    public_url = world[1]["citizen_a"].storage.from_("citizen_reports").get_public_url(mobile_path)
    assert httpx.get(public_url, timeout=30).content == image
    sos = submit(world[2]["citizen_a"], media_urls=[public_url])
    assert world[0].table("assistance_requests").select("media_urls").eq("id", sos["id"]).single().execute().data["media_urls"] == [public_url]


def test_export_totals_reconcile_with_postgres(world, operations):
    import csv
    from io import BytesIO, StringIO
    import openpyxl

    with psycopg.connect(STATUS["DB_URL"]) as connection:
        count = connection.execute("SELECT count(*) FROM public.incidents WHERE EXTRACT(YEAR FROM occurred_at AT TIME ZONE 'Asia/Kuala_Lumpur') = 2026").fetchone()[0]
    response = request("GET", "/analytics/export/csv?year=2026", world[2]["lead"])
    assert response.status_code == 200, response.text
    rows = list(csv.reader(StringIO(response.text)))
    start = next(i for i, row in enumerate(rows) if row[:2] == ["Month", "Total Incidents"]) + 1
    monthly = []
    for row in rows[start:]:
        if not row:
            break
        monthly.append(row)
    assert sum(int(row[1]) for row in monthly) == count
    states = request("GET", "/analytics/export/state-summary-csv?year=2026", world[2]["lead"])
    assert states.status_code == 200, states.text
    rows = list(csv.reader(StringIO(states.text)))
    start = next(i for i, row in enumerate(rows) if row[:2] == ["State / Territory", "Total Incidents"]) + 1
    assert sum(int(row[1]) for row in rows[start:] if len(row) >= 7) == count
    excel = request("GET", "/analytics/export/excel?year=2026", world[2]["lead"])
    assert excel.status_code == 200
    workbook = openpyxl.load_workbook(BytesIO(excel.content), data_only=True)
    months = {row[0] for row in monthly}
    assert sum(row[1] for row in workbook["Monthly Trends"].iter_rows(values_only=True) if row[0] in months) == count
