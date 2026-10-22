"""Two backend processes scanning at once (each runs the scheduler) must not
fail the whole scan or leave two current rows for one prediction."""

from __future__ import annotations

from app.services.intelligence import prediction_service as ps


def _cand(key, score):
    return {"prediction_key": key, "hazard_type": "Flood", "state": "Kelantan", "district": "Kota Bharu",
            "hazard_score": score, "confidence": 60, "projected_within_hours": 12, "exposed_population": 1000,
            "lat": 6.1, "lng": 102.2, "signals": {}}


def test_concurrent_writer_does_not_fail_scan_or_duplicate_current(fake_db, monkeypatch):
    fake_db.tables["hazard_predictions"] = [
        {"id": "old", "prediction_key": "flood:A", "version": 1, "is_current": True, "status": "active",
         "hazard_score": 60, "confidence": 60, "projected_within_hours": 12, "exposed_population": 1000},
    ]
    fake_db.tables["push_jobs"] = []
    raced = {"done": False}

    def other_process_wins(rows, row):
        # The other scan inserts version 2 of flood:A first; ours then conflicts.
        if row["prediction_key"] == "flood:A" and not raced["done"]:
            raced["done"] = True
            rows.append({**row, "id": "theirs"})
            raise RuntimeError("duplicate key value violates unique constraint uq_prediction_key_version")

    fake_db.unique["hazard_predictions"] = [other_process_wins]
    monkeypatch.setattr(ps, "compute_all_candidates",
                        lambda: ([_cand("flood:A", 90), _cand("flood:B", 70)],
                                 {"gdacs": True, "forecast": True, "air_quality": True}))

    result = ps.run_scan(with_advisory=False)

    assert result["status"] == "partial" and result["failed"] == ["flood:A"]
    assert result["written"] == 1  # flood:B still saved
    current_a = [r for r in fake_db.tables["hazard_predictions"]
                 if r["prediction_key"] == "flood:A" and r["is_current"]]
    assert [r["id"] for r in current_a] == ["theirs"]  # old row not made current again


def test_failed_insert_without_competitor_keeps_previous_current(fake_db, monkeypatch):
    fake_db.tables["hazard_predictions"] = [
        {"id": "old", "prediction_key": "flood:A", "version": 1, "is_current": True, "status": "active",
         "hazard_score": 60, "confidence": 60, "projected_within_hours": 12, "exposed_population": 1000},
    ]

    def reject(rows, row):
        raise RuntimeError("network timeout")

    fake_db.unique["hazard_predictions"] = [reject]
    monkeypatch.setattr(ps, "compute_all_candidates",
                        lambda: ([_cand("flood:A", 90)], {"gdacs": True, "forecast": True, "air_quality": True}))

    result = ps.run_scan(with_advisory=False)

    assert result["status"] == "partial"
    old = fake_db.tables["hazard_predictions"][0]
    assert old["is_current"] is True
