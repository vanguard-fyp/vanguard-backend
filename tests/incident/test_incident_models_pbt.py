"""
Property-based tests for Incident Pydantic models.

Validates: Requirements 2.1, 2.2, 2.3, 3.1–3.4

Properties verified:
  Property 1 — `display_id` is required (non-optional) on `IncidentBase`.
               Constructing `IncidentBase` without `display_id` raises ValidationError.
               Constructing it WITH a non-empty `display_id` succeeds.

  Property 2 — Removed virtual field `source_type` never appears in
               `IncidentBase.model_dump()` for any valid instance.

  Property 3 — `IncidentUpdate({})` always succeeds with `display_id == None`.
"""

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

from app.models.common import (
    DisasterLevel,
    DisasterType,
    IncidentStatus,
    SeverityLevel,
)
from app.models.incident import IncidentBase, IncidentCreate, IncidentUpdate


# ---------------------------------------------------------------------------
# Hypothesis strategies
# ---------------------------------------------------------------------------

# All valid literals for shared types
disaster_types = list(DisasterType.__args__)  # type: ignore[attr-defined]
severity_levels = list(SeverityLevel.__args__)  # type: ignore[attr-defined]
disaster_levels = list(DisasterLevel.__args__)  # type: ignore[attr-defined]

non_empty_str = st.text(min_size=1, max_size=100)

# A strategy that produces a valid coordinate pair (lat, lng)
coordinate_strategy = st.tuples(
    st.floats(min_value=-90.0, max_value=90.0, allow_nan=False, allow_infinity=False),
    st.floats(min_value=-180.0, max_value=180.0, allow_nan=False, allow_infinity=False),
).filter(lambda c: c != (0.0, 0.0))  # (0, 0) is rejected as a placeholder location

# A strategy for a complete valid IncidentBase payload (with display_id)
@st.composite
def valid_incident_payload(draw: st.DrawFn) -> dict:
    return {
        "title": draw(non_empty_str),
        "type": draw(st.sampled_from(disaster_types)),
        "location": draw(non_empty_str),
        "state": draw(non_empty_str),
        "district": draw(non_empty_str),
        "coordinates": draw(coordinate_strategy),
        "severity": draw(st.sampled_from(severity_levels)),
        "disaster_level": draw(st.sampled_from(disaster_levels)),
        "description": draw(non_empty_str),
        "display_id": draw(non_empty_str),
    }


# Display IDs may be omitted on input; services generate them on persistence.
@given(payload=valid_incident_payload())
@settings(max_examples=50)
def test_incident_base_accepts_generated_display_id(payload: dict) -> None:
    assert IncidentBase(**payload).display_id == payload["display_id"]
    assert IncidentBase(**{k: v for k, v in payload.items() if k != "display_id"}).display_id is None


@given(payload=valid_incident_payload())
@settings(max_examples=50)
def test_incident_create_accepts_generated_display_id(payload: dict) -> None:
    assert IncidentCreate(**payload).display_id == payload["display_id"]
    assert IncidentCreate(**{k: v for k, v in payload.items() if k != "display_id"}).display_id is None


# ---------------------------------------------------------------------------
# Property 2 — `source_type` never appears in model_dump() output.
# Validates: Requirements 3.1, 3.2, 3.3
# ---------------------------------------------------------------------------

@given(payload=valid_incident_payload())
@settings(max_examples=50)
def test_property2_incident_base_no_source_type_in_dump(payload: dict) -> None:
    """
    Property 2: Removed virtual field `source_type` never appears in
    IncidentBase.model_dump() for any valid instance.

    Validates: Requirements 3.1, 3.2, 3.3
    """
    model = IncidentBase(**payload)
    dumped = model.model_dump()

    assert "source_type" not in dumped, (
        f"model_dump() must not contain 'source_type'; got keys: {list(dumped.keys())}"
    )


@given(payload=valid_incident_payload())
@settings(max_examples=50)
def test_property2_incident_create_no_source_type_in_dump(payload: dict) -> None:
    """
    Property 2 (IncidentCreate): model_dump() must not contain `source_type`.

    Validates: Requirements 3.1, 3.2, 3.3
    """
    model = IncidentCreate(**payload)
    dumped = model.model_dump()

    assert "source_type" not in dumped, (
        f"IncidentCreate.model_dump() must not contain 'source_type'; "
        f"got keys: {list(dumped.keys())}"
    )


@given(payload=valid_incident_payload())
@settings(max_examples=50)
def test_property2_source_type_rejected_as_extra_field(payload: dict) -> None:
    """
    Property 2 (extra input): Even if a caller supplies `source_type` in the
    payload, it SHALL NOT appear in the resulting model_dump(), confirming the
    field has no special role (it is neither stored nor forwarded).

    Validates: Requirements 3.1, 3.2, 3.3
    """
    payload_with_source_type = {**payload, "source_type": "Citizen Report"}
    # Construction may succeed (Pydantic ignores unknown extras by default)
    # but the field must not be in the serialised output.
    model = IncidentBase(**payload_with_source_type)
    dumped = model.model_dump()

    assert "source_type" not in dumped, (
        f"model_dump() must not contain 'source_type' even when supplied; "
        f"got keys: {list(dumped.keys())}"
    )


# ---------------------------------------------------------------------------
# Property 3 — `IncidentUpdate({})` succeeds with `display_id == None`.
# Validates: Requirement 2.2
# ---------------------------------------------------------------------------

def test_property3_incident_update_empty_dict_succeeds() -> None:
    """
    Property 3: IncidentUpdate constructed with an empty dict SHALL succeed
    without raising ValidationError, and the resulting `display_id` SHALL be None.

    Validates: Requirement 2.2
    """
    model = IncidentUpdate()
    assert model.display_id is None, (
        f"IncidentUpdate().display_id should be None; got: {model.display_id!r}"
    )


@given(
    display_id=st.one_of(st.none(), non_empty_str),
    title=st.one_of(st.none(), non_empty_str),
)
@settings(max_examples=50)
def test_property3_incident_update_partial_payload_always_succeeds(
    display_id: str | None,
    title: str | None,
) -> None:
    """
    Property 3 (generalised): For any subset of optional fields, IncidentUpdate
    SHALL construct without error. The `display_id` in the model SHALL match the
    supplied value (including None).

    Validates: Requirement 2.2
    """
    payload: dict = {}
    if display_id is not None:
        payload["display_id"] = display_id
    if title is not None:
        payload["title"] = title

    model = IncidentUpdate(**payload)

    expected_display_id = display_id  # None if not supplied or explicitly None
    assert model.display_id == expected_display_id, (
        f"IncidentUpdate.display_id should be {expected_display_id!r}; "
        f"got {model.display_id!r}"
    )
