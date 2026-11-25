"""JKM relief centres: context only, and an unreadable feed is never "none open"."""

from __future__ import annotations

import pytest

from app.services.copilot.copilot_service import _relief_gap_tasks
from app.services.intelligence import relief_centres as rc

# Shape of the live feed, Nov 2026.
FEED = {"points": [
    {"id": 11028, "name": "DEWAN SIANTAN", "latti": 3.15, "longi": 101.53, "negeri": "Selangor", "daerah": "Shah Alam",
     "mukim": "Kota Damansara", "bencana": "Banjir", "mangsa": 47, "keluarga": 11, "kapasiti": 94},
    {"id": 6738, "name": "SEKOLAH KEBANGSAAN JAYA SETIA", "latti": 3.36, "longi": 101.42, "negeri": "Selangor",
     "daerah": "Kuala Selangor", "mukim": "Ijok", "bencana": "Banjir", "mangsa": 68, "keluarga": 20, "kapasiti": 34},
    {"id": 12916, "name": "SEKOLAH KEBANGSAAN DATO\\' MAHARAJA LELA", "latti": 3.27, "longi": 101.35, "negeri": "Selangor",
     "daerah": "Kuala Selangor", "mukim": "Jeram", "bencana": "Banjir", "mangsa": 0, "keluarga": 0, "kapasiti": 0},
    {"id": 5, "name": "DEWAN KOSONG", "latti": 4.5, "longi": 101.0, "negeri": "Perak", "daerah": "Kinta",
     "mukim": "Ipoh", "bencana": "Banjir", "mangsa": 0, "keluarga": 0, "kapasiti": 0},
]}
CENTRES = rc.parse_points(FEED)


def test_feed_is_parsed_and_an_empty_list_means_none_open():
    assert rc.parse_points([]) == []
    assert CENTRES[2]["name"] == "SEKOLAH KEBANGSAAN DATO' MAHARAJA LELA"
    assert (CENTRES[0]["victims"], CENTRES[0]["capacity_pct"], CENTRES[0]["lat"]) == (47, 94, 3.15)


@pytest.mark.parametrize("bad", [{}, {"points": "x"}, {"points": [{"id": 1}]}, "error", None])
def test_an_unexpected_shape_is_rejected_not_read_as_none_open(bad):
    with pytest.raises(ValueError):
        rc.parse_points(bad)


def test_feed_down_is_unknown_and_is_retried(monkeypatch):
    calls = []
    monkeypatch.setattr(rc, "_fetch", lambda: calls.append(1))
    assert rc.centres() is None and rc.centres() is None
    assert len(calls) == 1  # short retry window, not one request per caller
    assert rc.attach([{"state": "Selangor", "district": "Shah Alam"}])[0]["relief_centres"] is None


def test_attach_matches_the_districts_and_never_touches_the_score():
    row = {"state": "Selangor", "district": "Shah Alam", "hazard_score": 70,
           "signals": {"districts_affected": ["Shah Alam", "KUALA SELANGOR"]}}
    out = rc.attach([row], CENTRES)[0]
    assert out["relief_centres"] == {"open": 3, "victims": 115, "families": 31, "nearly_full": 1, "source": rc.SOURCE}
    assert out["hazard_score"] == 70
    none_there = rc.attach([{"state": "Johor", "district": "Muar"}], CENTRES)[0]
    assert none_there["relief_centres"]["open"] == 0


def test_districts_with_victims_and_no_incident_become_a_task():
    incidents = [{"state": "Selangor", "district": "Kampung X", "administrative_district": "SHAH ALAM"}]
    gaps = rc.uncovered_districts(CENTRES, incidents)
    assert [g["district"] for g in gaps] == ["Kuala Selangor"]  # Kinta's centre is empty; Shah Alam is covered
    task = _relief_gap_tasks(gaps)[0]
    assert task["title"] == "No incident recorded: Kuala Selangor, Selangor"
    assert "2 relief centres open with 68 victims" in task["description"]
    assert _relief_gap_tasks([{**gaps[0], "open": 1}])[0]["description"].startswith("JKM reports 1 relief centre open")


def test_copilot_sees_the_counts_and_is_told_when_the_feed_is_down(monkeypatch):
    from agent.workflows import copilot as wf

    base = {**wf._EMPTY_CTX, "relief_centres": rc.by_district(CENTRES)}
    assert '"victims_in_centres": 68' in wf.compact_context(base)
    monkeypatch.setattr(rc, "_fetch", lambda: None)
    rc.clear_cache()
    unavailable: list[str] = []
    assert wf._safe("jkm_relief_centres", wf._relief_centres, [], unavailable) == []
    assert unavailable == ["jkm_relief_centres"]


def test_a_city_name_is_placed_in_its_district_by_coordinates(monkeypatch):
    from app.services.geo import administrative_area_service as aas

    monkeypatch.setattr(aas, "_cached_areas", lambda: ({"state": "Selangor", "district": "Petaling"},))
    monkeypatch.setattr(aas, "resolve_area_for_point", lambda lat, lng: {"state": "Selangor", "district": "Petaling"})
    found = [dict(CENTRES[0])]
    rc._place(found)
    assert found[0]["admin_district"] == "Petaling" and found[0]["district"] == "Shah Alam"
    assert rc.for_area(found, "Selangor", ["Petaling"]) == found
    assert rc.by_district(found)[0]["district"] == "Petaling"
    # An incident filed under either name counts as covered.
    for name in ("Petaling", "Shah Alam"):
        assert rc.uncovered_districts(found, [{"state": "Selangor", "district": name}]) == []
    assert len(rc.uncovered_districts(found, [])) == 1


def test_a_place_that_cannot_be_located_is_left_as_published(monkeypatch):
    from app.services.geo import administrative_area_service as aas

    monkeypatch.setattr(aas, "_cached_areas", lambda: ({"state": "Selangor", "district": "Petaling"},))
    monkeypatch.setattr(aas, "resolve_area_for_point", lambda lat, lng: {"state": "Perak", "district": "Kinta"})
    found = [dict(CENTRES[0])]
    rc._place(found)
    assert "admin_district" not in found[0]  # never moved into another state


def test_briefing_never_waits_on_the_jkm_site(monkeypatch):
    """centres_nowait returns at once: unknown before the first fetch, then the
    last good list (even past its cache time) while a refresh runs behind it."""
    import threading
    import time as _time

    rc.clear_cache()
    gate = threading.Event()
    fetched = threading.Event()

    def slow_fetch():
        gate.wait(5)
        fetched.set()
        return [dict(c) for c in CENTRES]

    monkeypatch.setattr(rc, "_fetch", slow_fetch)
    monkeypatch.setattr(rc, "_place", lambda found: None)

    start = _time.monotonic()
    assert rc.centres_nowait() is None  # nothing cached yet: unknown, no wait
    assert _time.monotonic() - start < 1
    gate.set()
    assert fetched.wait(5)
    for _ in range(50):  # let the background thread store the result
        if rc.centres_nowait():
            break
        _time.sleep(0.02)
    assert len(rc.centres_nowait() or []) == len(CENTRES)

    # Past its cache time the old list is still served instantly.
    with rc._lock:
        rc._cache["at"] -= rc.CACHE_SECONDS + 1
    gate.clear()
    start = _time.monotonic()
    assert len(rc.centres_nowait() or []) == len(CENTRES)
    assert _time.monotonic() - start < 1
    gate.set()
    rc.clear_cache()
