"""Citizen-facing predictions: warning-level only, public fields only."""

from unittest.mock import patch

from app.services.intelligence import prediction_service

_ROWS = [
    {
        "id": "p1", "hazard_type": "Flood", "state": "Pahang", "district": "Kuantan",
        "lat": 3.8, "lng": 103.3, "projected_within_hours": 6.0, "confidence": 80,
        "advisory": "Possible flood.", "generated_at": "2026-10-25T10:00:00+08:00",
        "hazard_score": 91, "signals": {"basis": "observed", "radius_km": 20},
        "evidence": [{"key": "jps"}], "reviewed_by_user_id": "officer-1",
    },
    {
        "id": "p2", "hazard_type": "Haze", "state": "Selangor", "district": "Klang",
        "lat": 3.0, "lng": 101.4, "projected_within_hours": None, "confidence": 50,
        "advisory": None, "generated_at": "2026-10-25T09:00:00+08:00",
        "hazard_score": 62, "signals": {}, "evidence": [],
    },
]


def _setting(value):
    return lambda key: value if key == "PUSH_PREDICTION_MIN_SCORE" else None


def test_only_warning_level_predictions_with_public_fields():
    with patch.object(prediction_service, "list_current", return_value=_ROWS), \
            patch("app.services.system.settings_service.setting", _setting(80)):
        out = prediction_service.list_public()

    assert [p["id"] for p in out] == ["p1"]  # 62 < 80 stays officer-only
    p = out[0]
    assert p["observed"] is True
    # Officer-only data never reaches citizens.
    for hidden in ("hazard_score", "signals", "evidence", "reviewed_by_user_id"):
        assert hidden not in p


def test_none_when_citizen_warnings_are_off():
    with patch.object(prediction_service, "list_current", return_value=_ROWS), \
            patch("app.services.system.settings_service.setting", _setting(0)):
        assert prediction_service.list_public() == []
