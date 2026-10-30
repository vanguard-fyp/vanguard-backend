"""Test prediction scan and ensure compute_candidates runs without AttributeError."""

from unittest.mock import MagicMock, patch
from app.services.intelligence import prediction_service


def test_compute_candidates_no_attribute_error():
    """Verify compute_candidates imports predict_emerging cleanly and doesn't fail on _coord."""
    fake_alert = {
        "id": "gdacs_123",
        "hazardType": "Flood",
        "lat": 3.139,
        "lng": 101.686,
        "date": "2026-10-10T12:00:00Z",
        "alertLevel": "orange",
        "affectedPopulation": 1000,
    }
    with patch("agent.tools.disaster.get_active_alerts", return_value=[fake_alert]):
        candidates = prediction_service.compute_candidates()
        assert isinstance(candidates, list)


def test_history_label_counts_confirmed_same_hazard_events_in_the_district(fake_db):
    from app.services.intelligence import prediction_service as ps
    from app.services.base import get_myr_now
    from tests.conftest import FLOOD_TYPE_ID

    recent = get_myr_now().isoformat()
    base = {"state": "Kelantan", "district": "Kota Bharu", "disaster_type_id": FLOOD_TYPE_ID, "occurred_at": recent}
    fake_db.tables["incidents"] = [
        {**base, "id": "a", "status": "Resolved"},
        {**base, "id": "b", "status": "Verified"},
        {**base, "id": "c", "status": "Rejected"},                       # not a confirmed event
        {**base, "id": "d", "status": "Resolved", "district": "Pasir Mas"},  # other district
    ]
    rows = ps.attach_history([
        {"hazard_type": "Flash Flood", "state": "Kelantan", "district": "Kota Bharu"},  # judged with floods
        {"hazard_type": "Flood", "state": "Kelantan", "district": "Pasir Mas"},
        {"hazard_type": "Haze", "state": "Kelantan", "district": "Kota Bharu"},
    ])
    assert rows[0]["history"]["confirmed_events"] == 2 and rows[0]["history"]["prone"] is True
    assert rows[0]["history"]["label"] == "Historically flood-prone"
    assert rows[1]["history"]["confirmed_events"] == 1 and rows[1]["history"]["label"] is None
    assert rows[2]["history"]["confirmed_events"] == 0
