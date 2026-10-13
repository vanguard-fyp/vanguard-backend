"""The administrative-area cache must not remember a failed or empty load."""

from unittest.mock import patch

from fastapi import HTTPException

from app.services.geo import administrative_area_service as aas

ROWS = [{"id": "a1", "state": "Selangor", "district": "Klang", "centroid_lat": 3.0, "centroid_lng": 101.4}]


def test_failed_load_is_retried_not_cached():
    aas.clear_area_cache()
    with patch.object(aas, "list_administrative_areas", side_effect=HTTPException(500, "db down")):
        assert aas._cached_areas() == ()
    # within the back-off window it does not hammer the DB
    with patch.object(aas, "list_administrative_areas", return_value=ROWS) as ok:
        assert aas._cached_areas() == ()
        assert ok.call_count == 0
    # after the window it loads and then keeps the good result
    with patch.object(aas, "_AREA_RETRY_SECONDS", 0.0), patch.object(aas, "list_administrative_areas", return_value=ROWS) as ok:
        assert aas._cached_areas() == tuple(ROWS)
        assert aas._cached_areas() == tuple(ROWS)
        assert ok.call_count == 1
    aas.clear_area_cache()


def test_empty_table_is_not_cached():
    aas.clear_area_cache()
    with patch.object(aas, "_AREA_RETRY_SECONDS", 0.0):
        with patch.object(aas, "list_administrative_areas", return_value=[]):
            assert aas._cached_areas() == ()
        with patch.object(aas, "list_administrative_areas", return_value=ROWS):
            assert aas._cached_areas() == tuple(ROWS)
    aas.clear_area_cache()
