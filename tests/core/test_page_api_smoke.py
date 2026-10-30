"""Read and export contracts used by the web and mobile pages."""

from io import BytesIO
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.core.cache import clear_cache
from app.core.security import get_current_user
from tests.conftest import INCIDENT_ID, OFFICER_ID


@pytest.fixture
def page_client(fake_db):
    clear_cache()
    fake_db.tables["users"][0].update(email="officer@example.invalid", status="Active")
    app.dependency_overrides[get_current_user] = lambda: {
        "id": OFFICER_ID, "role": "NADMA Lead Officer", "name": "Test officer",
    }
    yield TestClient(app)
    app.dependency_overrides.clear()
    clear_cache()


@pytest.mark.parametrize("path", [
    "/incidents", f"/incidents/{INCIDENT_ID}", f"/incidents/{INCIDENT_ID}/logs",
    "/incidents/affected-areas", "/incidents/evacuation-routes",
    "/incidents/assistance-requests", "/missions", "/missions/teams",
    "/resources/inventory", "/resources/requests", "/warehouses", "/announcements",
    "/notifications", "/users", "/analytics/summary", "/analytics/kpi-trends",
    "/analytics/activity-feed", "/analytics/severity-distribution",
    "/analytics/response-trends", "/analytics/team-capacity",
    "/analytics/resource-utilization", "/analytics/network-graph",
    "/analytics/monthly-trends", "/analytics/disaster-types",
    "/analytics/agency-response-times", "/analytics/state-heatmap",
])
def test_page_read_response(page_client, path):
    response = page_client.get(f"/api/v1{path}")
    assert response.status_code == 200, response.text
    assert isinstance(response.json(), (dict, list))


def test_hazard_overlay_does_not_invent_affected_population(page_client):
    response = page_client.get("/api/v1/incidents/affected-areas")
    assert response.status_code == 200, response.text
    area = response.json()[0]
    assert area["affected_population"] in (None, 0), area


@pytest.mark.parametrize("available,events,expected", [(True, [], 200), (False, [], 503), (False, [{"id": "old-alert"}], 200)])
def test_global_feed_distinguishes_empty_unavailable_and_stale(page_client, monkeypatch, available, events, expected):
    from app.services import gdacs_service

    monkeypatch.setattr(gdacs_service, "get_live_global_disasters", lambda **_: events)
    monkeypatch.setattr(gdacs_service, "gdacs_status", lambda: {"available": available, "fetched_at": "2026-10-28T01:00:00Z"})
    response = page_client.get("/api/v1/incidents/global")
    assert response.status_code == expected
    if available:
        assert response.json() == [] and "X-Data-Stale" not in response.headers
    elif events:
        # Feed down: the retained alerts are returned, marked stale (not an error page).
        assert response.json() == events
        assert response.headers["X-Data-Stale"] == "true"
        assert response.headers["X-Data-Fetched-At"] == "2026-10-28T01:00:00Z"


@pytest.mark.parametrize("kind", ["csv", "state-summary-csv", "excel", "pdf"])
def test_analytics_export(page_client, kind):
    response = page_client.get(f"/api/v1/analytics/export/{kind}?year=2026")
    assert response.status_code == 200, response.text
    assert "attachment" in response.headers["content-disposition"]
    if kind == "pdf":
        assert response.content.startswith(b"%PDF-")
        assert b"%%EOF" in response.content[-100:]
    elif kind == "excel":
        with ZipFile(BytesIO(response.content)) as workbook:
            assert "xl/workbook.xml" in workbook.namelist()
            assert any(name.startswith("xl/worksheets/") for name in workbook.namelist())
    else:
        assert len(response.text.splitlines()) > 1


@pytest.mark.parametrize("kind", ["sitrep-pdf", "sitrep-poster"])
def test_incident_export(page_client, kind):
    response = page_client.get(f"/api/v1/incidents/{INCIDENT_ID}/{kind}")
    assert response.status_code == 200, response.text
    assert response.content.startswith(b"%PDF-")
    assert b"%%EOF" in response.content[-100:]
