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
