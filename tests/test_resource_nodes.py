"""Unit + property tests for the resource allocation nodes (no DB).

Validates: Requirements 4.1, 4.2, 4.3, 4.9

These tests exercise only the pure/deterministic nodes (``parse_request``,
``compute_availability``) and the missing-inventory abort path. No Supabase
access occurs: the DB-reading nodes (``get_inventory``, ``get_allocations``,
``get_incident_priority``) are not invoked here.
"""

from __future__ import annotations

from hypothesis import given
from hypothesis import strategies as st

from agent.nodes.resource.compute_availability import compute_availability
from agent.nodes.resource.parse_request import parse_request
from agent.state.resource_state import ResourceState

# ---------------------------------------------------------------------------
# parse_request
# ---------------------------------------------------------------------------


def test_parse_request_extracts_fields_from_valid_request() -> None:
    state: ResourceState = {
        "request": {
            "resource_type_id": "rt-123",
            "quantity_requested": 50,
            "urgency": "High",
            "incident_id": "inc-9",
        }
    }
    result = parse_request(state)

    assert result["resource_type_id"] == "rt-123"
    assert result["quantity_requested"] == 50
    assert result["urgency"] == "High"
    assert result["incident_id"] == "inc-9"
    assert not result.get("abort")
    assert not result.get("errors")


def test_parse_request_flags_non_positive_quantity() -> None:
    state: ResourceState = {
        "request": {"resource_type_id": "rt-1", "quantity_requested": 0}
    }
    result = parse_request(state)

    assert result["quantity_requested"] is None
    assert result.get("abort") is True
    assert any("quantity_requested" in e for e in result["errors"])


def test_parse_request_flags_missing_request() -> None:
    state: ResourceState = {}
    result = parse_request(state)

    assert result.get("abort") is True
    assert result["errors"]


@given(qty=st.integers(min_value=1, max_value=1_000_000))
def test_parse_request_accepts_any_positive_int(qty: int) -> None:
    state: ResourceState = {
        "request": {"resource_type_id": "rt", "quantity_requested": qty}
    }
    result = parse_request(state)

    assert result["quantity_requested"] == qty
    assert not result.get("abort")


# ---------------------------------------------------------------------------
# compute_availability (Req 4.3)
# ---------------------------------------------------------------------------


def test_compute_availability_subtracts_committed_from_stock() -> None:
    state: ResourceState = {
        "inventory": {
            "stock_level": 100,
            "min_threshold": 20,
            "status": "Sufficient",
        },
        "committed_qty": 30,
    }
    result = compute_availability(state)

    assert result["available_qty"] == 70
    assert result["availability_status"] == "Sufficient"


def test_compute_availability_floors_at_zero_when_over_committed() -> None:
    state: ResourceState = {
        "inventory": {"stock_level": 10, "min_threshold": 5, "status": "Critical"},
        "committed_qty": 25,
    }
    result = compute_availability(state)

    assert result["available_qty"] == 0
    assert result["availability_status"] == "Critical"


@given(
    stock=st.integers(min_value=0, max_value=10_000),
    committed=st.integers(min_value=0, max_value=10_000),
)
def test_compute_availability_formula_property(stock: int, committed: int) -> None:
    """available_qty == max(0, stock_level - committed_qty) for all inputs."""
    state: ResourceState = {
        "inventory": {"stock_level": stock, "status": "Sufficient"},
        "committed_qty": committed,
    }
    result = compute_availability(state)

    assert result["available_qty"] == max(0, stock - committed)


# ---------------------------------------------------------------------------
# Missing-inventory abort path (Req 4.9)
# ---------------------------------------------------------------------------


def test_missing_inventory_aborts_without_availability() -> None:
    """A None inventory + abort flag yields no availability recommendation."""
    state: ResourceState = {
        "inventory": None,
        "abort": True,
        "committed_qty": 0,
    }
    result = compute_availability(state)

    assert result["available_qty"] == 0
    assert result["availability_status"] is None
