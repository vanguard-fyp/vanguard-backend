"""Unit tests for the agent-backed Sentinel copilot workflow (task 17.2).

Validates: Requirements 17.5

No network, LLM, or Supabase access occurs. The tool layer
(``agent.tools.disaster`` / ``agent.tools.resources``) is monkeypatched to
small in-memory fakes and ``agent.models.llm.generate_structured`` is stubbed.
There is no rule-based chatbot: when no model can answer, the turn says so.
"""

from __future__ import annotations

import agent.tools.disaster as disaster
import agent.tools.resources as resources
from agent.workflows import copilot as copilot_wf

_RESPONSE_KEYS = {
    "reply",
    "timestamp",
    "role",
    "suggestions",
    "activeIncidentsCount",
    "criticalCount",
    "unreadAlertsCount",
}


def _install_fake_tools(monkeypatch) -> None:
    """Point the tool layer at small deterministic fakes (no DB)."""
    incidents = [
        {"id": "i1", "status": "Unverified", "severity": "High", "title": "Flood A",
         "location": "Kampung X"},
        {"id": "i2", "status": "Responding", "severity": "Critical", "title": "Flood B",
         "district": "Temerloh", "state": "Pahang"},
        {"id": "i3", "status": "Resolved", "severity": "Low", "title": "Old"},
    ]
    monkeypatch.setattr(disaster, "get_incidents", lambda filters=None: list(incidents))
    monkeypatch.setattr(
        resources, "get_teams",
        lambda status=None: [{"id": "t1", "name": "Alpha", "status": "Available"}],
    )
    monkeypatch.setattr(
        resources, "get_pending_requests",
        lambda status="Pending Approval": [
            {"quantity_requested": 10, "district": "Temerloh", "urgency": "Critical"}
        ],
    )
    monkeypatch.setattr(
        resources, "get_low_inventory",
        lambda statuses=("Critical", "Low Stock"): [
            {"stock_level": 2, "min_threshold": 20}
        ],
    )


from agent.models import llm  # noqa: E402
from agent.workflows.copilot import CopilotTurn  # noqa: E402


def _stub_llm(monkeypatch, *turns):
    """generate_structured returns the given turns in order (and records prompts)."""
    queue = list(turns)
    prompts: list[str] = []

    def fake(prompt, schema, **_k):
        prompts.append(prompt)
        item = queue.pop(0)
        if isinstance(item, Exception):
            raise item
        return schema.model_validate(item)

    monkeypatch.setattr(llm, "generate_structured", fake)
    return prompts


def test_no_provider_reports_unavailable_without_canned_answer(monkeypatch) -> None:
    _install_fake_tools(monkeypatch)
    _stub_llm(monkeypatch, llm.LLMUnavailableError("quota on every provider"))

    result = copilot_wf.run_agent_copilot_chat("what should I do?", current_user={"id": "u1", "role": "Admin"})

    assert _RESPONSE_KEYS.issubset(result.keys())
    assert result["source"] == "unavailable"
    assert "unavailable" in result["reply"]
    assert "2 active incidents" in result["reply"]  # live counts, not a canned answer
    assert result["activeIncidentsCount"] == 2 and result["criticalCount"] == 1 and result["unreadAlertsCount"] == 1


def test_llm_answer_uses_model_text_and_live_counts(monkeypatch) -> None:
    _install_fake_tools(monkeypatch)
    prompts = _stub_llm(monkeypatch, {"decision": "answer", "reply": "Prioritise Flood B in Temerloh.",
                                      "follow_ups": ["Which teams are available?"]})

    result = copilot_wf.run_agent_copilot_chat(
        "status please", current_user={"id": "u2", "role": "Disaster Management Officer"}, thread_id="t-success"
    )

    assert result["source"] == "llm" and result["guardrail"] == "allow"
    assert result["reply"] == "Prioritise Flood B in Temerloh."
    assert result["suggestions"] == ["Which teams are available?"]
    assert result["activeIncidentsCount"] == 2
    # The model sees the live data and the officer message as fenced blocks.
    assert "Flood B" in prompts[0] and "<officer_message>" in prompts[0]


def test_clarify_and_decline_decisions_map_to_guardrail_labels(monkeypatch) -> None:
    _install_fake_tools(monkeypatch)
    _stub_llm(
        monkeypatch,
        {"decision": "clarify", "reply": "Which flood do you mean: Flood A or Flood B?"},
        {"decision": "decline_action", "reply": "I cannot dispatch teams. Use Rescue Operations > Mission Wizard."},
    )
    a = copilot_wf.run_agent_copilot_chat("update me on the flood", current_user={"id": "u4"}, thread_id="t-c")
    b = copilot_wf.run_agent_copilot_chat("send Alpha there now", current_user={"id": "u4"}, thread_id="t-c")
    assert a["guardrail"] == "clarify" and a["source"] == "llm"
    assert b["guardrail"] == "refuse_action" and b["source"] == "llm"


def test_rejected_reply_gets_one_repair_attempt(monkeypatch) -> None:
    _install_fake_tools(monkeypatch)
    prompts = _stub_llm(
        monkeypatch,
        {"decision": "answer", "reply": "About 4500 people are trapped."},
        {"decision": "answer", "reply": "The affected population is not reported in the data."},
    )
    result = copilot_wf.run_agent_copilot_chat("how many trapped?", current_user={"id": "u5"}, thread_id="t-r")
    assert result["source"] == "llm"
    assert result["reply"] == "The affected population is not reported in the data."
    assert "unsupported_number:4500" in prompts[1]


def test_reply_failing_validation_twice_is_not_shown(monkeypatch) -> None:
    _install_fake_tools(monkeypatch)
    _stub_llm(
        monkeypatch,
        {"decision": "answer", "reply": "I have dispatched Alpha."},
        {"decision": "answer", "reply": "I have dispatched Alpha."},
    )
    result = copilot_wf.run_agent_copilot_chat("dispatch?", current_user={"id": "u6"}, thread_id="t-x")
    assert result["source"] == "unavailable"
    assert "dispatched" not in result["reply"]


def test_conversation_memory_records_turns(monkeypatch) -> None:
    _install_fake_tools(monkeypatch)
    _stub_llm(monkeypatch, {"decision": "answer", "reply": "ack"})
    from agent.memory.conversation import conversation_memory

    conversation_memory.reset("t-mem")
    copilot_wf.run_agent_copilot_chat("hello", current_user={"id": "u3"}, thread_id="t-mem")
    history = conversation_memory.history("t-mem")
    assert [t["role"] for t in history] == ["user", "assistant"]
    assert history[0]["content"] == "hello" and history[1]["content"] == "ack"


def test_turn_schema_rejects_unknown_decision() -> None:
    import pytest
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        CopilotTurn.model_validate({"decision": "execute", "reply": "x"})
