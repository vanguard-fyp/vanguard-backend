"""Deterministic allocation plan behind the AI Decision Advisory."""

from app.services.resource.advisory_service import plan_allocation

ALT = [{"warehouse_id": "W2", "warehouse_name": "KT Depot", "spare_quantity": 250}]


def plan(**kw):
    base = dict(requested=60, urgency="High", unit="packs", depot_name="KB Depot", stock=200, min_threshold=50,
                ahead=[], alternatives=ALT, incident=None)
    base.update(kw)
    return plan_allocation(**base)


def test_full_when_stock_covers_it_above_safety_level():
    p = plan()
    assert p["decision"] == "approve_full" and p["recommended_quantity"] == 60
    assert p["action"] == "Approve all 60 packs from KB Depot."
    assert p["restock_quantity"] == 0


def test_earlier_requests_are_served_first():
    p = plan(stock=100, ahead=[{"display_id": "REQ-9", "quantity": 80, "urgency": "Critical"}])
    # 100 - 80 promised = 20 free; High may use safety stock → 20 now, 40 from KT Depot
    assert p["decision"] == "approve_partial" and p["recommended_quantity"] == 20
    assert p["split"][1] == {"warehouse_id": "W2", "warehouse_name": "KT Depot", "quantity": 40}
    assert "REQ-9 (Critical)" in p["reasons"][0]
    assert p["restock_quantity"] == 50  # depot ends at 0 vs safety level 50


def test_low_urgency_does_not_eat_safety_stock():
    p = plan(urgency="Medium", stock=80)
    # only 80 - 50 = 30 usable above the safety level
    assert p["recommended_quantity"] == 30 and "safety stock" in p["action"]
    assert p["split"][1]["quantity"] == 30


def test_cannot_fulfil_points_to_other_depot_or_replenishment():
    p = plan(stock=0)
    assert p["decision"] == "cannot_fulfil" and "KT Depot" in p["action"]
    q = plan(stock=0, alternatives=[])
    assert "raise a replenishment" in q["action"] and q["uncovered_quantity"] == 60


def test_incident_context_is_a_reason():
    p = plan(incident={"display_id": "INC-1", "severity": "Critical", "ai_priority_score": 76, "affected_population": 34500})
    assert p["reasons"][-1] == "For INC-1: Critical, AI priority 76, 34,500 affected."


def test_llm_explanation_is_cached_and_only_on_request(monkeypatch):
    from pydantic import BaseModel

    from agent.models import llm
    from app.services.resource import advisory_service as adv

    class Out(BaseModel):
        rationale: str

    calls = []
    monkeypatch.setattr(llm, "is_configured", lambda: True)
    monkeypatch.setattr(llm, "last_used_model", lambda: "test")

    def fake(prompt, schema, **_):
        calls.append(prompt)
        raise RuntimeError("quota")

    monkeypatch.setattr(llm, "generate_structured", fake)
    adv.clear_explanation_cache()
    facts = {"decision": "approve_full", "requested": 10}
    first = adv._explain("resource request decision", facts, Out)
    again = adv._explain("resource request decision", facts, Out)
    assert first["status"] == "failed" and again.get("cached") is True
    assert len(calls) == 1  # a failing model is not called again on the next click
    adv._explain("resource request decision", {**facts, "requested": 11}, Out)
    assert len(calls) == 2  # new stock situation → new explanation
    adv.clear_explanation_cache()
