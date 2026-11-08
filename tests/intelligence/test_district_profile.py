"""DOSM district figures: context beside a warning, never part of its score."""

from __future__ import annotations

from app.services.intelligence import district_profile as dp


def test_a_district_has_its_poverty_and_age_figures():
    p = dp.for_district("Sabah", "Pitas")
    assert p is not None and p["poverty_pct"] == 50.0 and p["poverty_scope"] == "district"
    assert 0 < p["age_65_plus_pct"] < 100 and 0 < p["under_5_pct"] < 100
    assert p["poverty_year"] == 2024 and p["source"] == "DOSM"


def test_names_that_dosm_spells_differently_are_found():
    for state, district in (("Selangor", "Hulu Langat"), ("Pulau Pinang", "Timor Laut"),
                            ("Pulau Pinang", "Seberang Perai Utara"), ("Terengganu", "Hulu Terengganu"),
                            ("Kelantan", "Lojing"), ("Sabah", "Pensiangan")):
        assert dp.for_district(state, district) is not None, district


def test_city_states_use_a_labelled_state_figure():
    for state, district in (("Perlis", "Kangar"), ("Kuala Lumpur", "Kuala Lumpur")):
        p = dp.for_district(state, district)
        assert p is not None and p["poverty_scope"] == "state"


def test_districts_we_could_not_map_are_blank_not_guessed():
    assert dp.for_district("Sarawak", "Kuching") is None  # our division, not DOSM's district
    assert dp.for_district("Sabah", "Labuk Sagut") is None
    assert dp.for_district("Johor", "Nowhere") is None


def test_attach_leaves_the_score_alone():
    row = dp.attach([{"state": "Sabah", "district": "Pitas", "hazard_score": 70, "confidence": 80}])[0]
    assert (row["hazard_score"], row["confidence"]) == (70, 80)
    assert row["district_profile"]["poverty_pct"] == 50.0
    assert dp.attach([{"state": "Sarawak", "district": "Miri"}])[0]["district_profile"] is None
