"""Unit tests for the Resource Management agent (task 11.3), no network/DB.

Validates: Requirements 4.4, 4.7, 4.8, 4.9

The tool layer (``agent.tools.resources`` / ``agent.tools.disaster``) is
monkeypatched so no Supabase access occurs (the agent writes nothing to the
database). These tests therefore exercise the full ``recommend`` +
``build_recommendation`` pipeline through ``run_resource_allocation`` offline.
"""

from __future__ import annotations

import agent.models.llm as llm_mod
from agent.agents.resource_agent import run_resource_allocation
from agent.tools import disaster as disaster_tools
from agent.tools import resources as resource_tools


def _stub_rationale(*_a, **_k) -> str:
    """Deterministic offline stand-in for the LLM rationale draft."""
    return "Stubbed rationale for offline verification."


def test_over_request_partial_allocation_and_shortage(monkeypatch) -> None:
    """requested=100, stock=40, no commitments → recommend 40, shortage 60.

    Validates: Requirements 4.7, 4.8
    """
    monkeypatch.setattr(
        resource_tools,
        "get_inventory",
        lambda _rt: {"stock_level": 40, "min_threshold": 10, "status": "Low Stock"},
    )
    monkeypatch.setattr(resource_tools, "get_requests", lambda *_a, **_k: [])
    monkeypatch.setattr(disaster_tools, "get_incidents", lambda *_a, **_k: [])
    monkeypatch.setattr(llm_mod, "generate_text", _stub_rationale)

    result = run_resource_allocation(
        {"resource_type_id": "rt-1", "quantity_requested": 100, "urgency": "High"}
    )

    assert result.recommended_qty == 40
    assert result.shortage_qty == 60
    assert result.availability_status == "Low Stock"
    assert result.error is None
    # recommended + shortage == requested (Req 4.7)
    assert result.recommended_qty + result.shortage_qty == 100


def test_missing_inventory_returns_error_and_no_recommendation(monkeypatch) -> None:
    """A missing warehouse_inventory record aborts with an error, no recommendation.

    Validates: Requirements 4.9
    """
    monkeypatch.setattr(resource_tools, "get_inventory", lambda _rt: None)
    monkeypatch.setattr(resource_tools, "get_requests", lambda *_a, **_k: [])
    monkeypatch.setattr(disaster_tools, "get_incidents", lambda *_a, **_k: [])

    result = run_resource_allocation(
        {"resource_type_id": "rt-1", "quantity_requested": 100, "urgency": "High"}
    )

    assert result.recommendation is None
    assert result.recommended_qty == 0
    assert result.shortage_qty == 0
    assert result.error is not None
    assert "rt-1" in result.error


def test_full_request_met_from_stock(monkeypatch) -> None:
    """requested <= available → full allocation, zero shortage.

    Validates: Requirements 4.7, 4.8
    """
    monkeypatch.setattr(
        resource_tools,
        "get_inventory",
        lambda _rt: {"stock_level": 80, "min_threshold": 10, "status": "Sufficient"},
    )
    monkeypatch.setattr(resource_tools, "get_requests", lambda *_a, **_k: [])
    monkeypatch.setattr(disaster_tools, "get_incidents", lambda *_a, **_k: [])
    monkeypatch.setattr(llm_mod, "generate_text", _stub_rationale)

    result = run_resource_allocation(
        {"resource_type_id": "rt-1", "quantity_requested": 30, "urgency": "Medium"}
    )

    assert result.recommended_qty == 30
    assert result.shortage_qty == 0
    assert result.availability_status == "Sufficient"
    assert result.error is None
