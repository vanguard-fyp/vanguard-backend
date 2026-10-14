"""Provider chain in agent/models/llm.py: quota moves on, transient errors retry, schema reaches fallback."""

from __future__ import annotations

import httpx
import pytest
from pydantic import BaseModel

from agent.config.settings import agent_settings
from agent.models import llm


class _Out(BaseModel):
    answer: str


@pytest.fixture
def chain(monkeypatch):
    """Configure two Gemini models + an OpenAI-compatible fallback; record calls."""
    monkeypatch.setattr(agent_settings, "GEMINI_API_KEY", "g")
    monkeypatch.setattr(agent_settings, "GEMINI_MODEL_DEFAULT", "primary")
    monkeypatch.setattr(agent_settings, "GEMINI_MODEL_FALLBACK", "secondary")
    monkeypatch.setattr(agent_settings, "FALLBACK_LLM_API_KEY", "f")
    monkeypatch.setattr(agent_settings, "FALLBACK_LLM_MODEL", "free-model")
    monkeypatch.setattr(agent_settings, "LLM_MAX_RETRIES", 2)
    llm.reset_cooldowns()
    calls: list[str] = []
    behaviour: dict[str, list] = {}

    def make(label):
        def call(prompt, schema, timeout):
            calls.append(label)
            outcome = behaviour[label].pop(0) if behaviour.get(label) else RuntimeError("no behaviour")
            if isinstance(outcome, Exception):
                raise outcome
            return outcome
        return call

    monkeypatch.setattr(llm, "_gemini_call", lambda model: make(model))
    monkeypatch.setattr(llm, "_fallback_call", lambda model, *_a: make("fallback"))
    return calls, behaviour


def test_quota_skips_to_next_provider_without_retrying(chain):
    calls, behaviour = chain
    behaviour["primary"] = [RuntimeError("429 RESOURCE_EXHAUSTED")]
    behaviour["secondary"] = ["ok from secondary"]
    assert llm.generate_text("hi") == "ok from secondary"
    assert calls == ["primary", "secondary"]
    assert llm.last_used_model() == "gemini:secondary"


def test_reaches_openai_compatible_fallback_when_all_gemini_quota(chain):
    calls, behaviour = chain
    behaviour["primary"] = [RuntimeError("429")]
    behaviour["secondary"] = [RuntimeError("503 UNAVAILABLE")]
    behaviour["fallback"] = ['```json\n{"answer": "from fallback"}\n```']
    out = llm.generate_structured("q", _Out, retries=0)
    assert out.answer == "from fallback"
    assert calls == ["primary", "secondary", "fallback"]
    assert llm.last_used_model() == "fallback:free-model"


def test_transient_errors_retry_same_provider(chain):
    calls, behaviour = chain
    behaviour["primary"] = [httpx.ConnectError("boom"), "recovered"]
    assert llm.generate_text("hi") == "recovered"
    assert calls == ["primary", "primary"]


def test_invalid_json_moves_on_after_retries(chain):
    calls, behaviour = chain
    behaviour["primary"] = ["not json", "still not json"]
    behaviour["secondary"] = ['{"answer": "valid"}']
    assert llm.generate_structured("q", _Out, retries=1).answer == "valid"
    assert calls == ["primary", "primary", "secondary"]


def test_all_providers_failing_raises_explicit_error(chain):
    _, behaviour = chain
    behaviour["primary"] = [RuntimeError("429")]
    behaviour["secondary"] = [RuntimeError("429")]
    behaviour["fallback"] = [RuntimeError("429")]
    with pytest.raises(llm.LLMUnavailableError):
        llm.generate_text("hi")


def test_no_gemini_key_goes_straight_to_fallback(chain, monkeypatch):
    calls, behaviour = chain
    monkeypatch.setattr(agent_settings, "GEMINI_API_KEY", "")
    behaviour["fallback"] = ["fallback text"]
    assert llm.generate_text("hi") == "fallback text"
    assert calls == ["fallback"]


def test_nothing_configured(monkeypatch):
    monkeypatch.setattr(agent_settings, "GEMINI_API_KEY", "")
    monkeypatch.setattr(agent_settings, "FALLBACK_LLM_API_KEY", "")
    assert llm.is_configured() is False
    with pytest.raises(llm.LLMUnavailableError):
        llm.generate_text("hi")


def test_fallback_request_carries_the_json_schema(monkeypatch):
    """OpenAI-compatible APIs get the schema in the system message (Gemini gets it natively)."""
    monkeypatch.setattr(agent_settings, "FALLBACK_LLM_API_KEY", "f")
    sent = {}

    class _Resp:
        status_code = 200

        def raise_for_status(self):
            return None

        def json(self):
            return {"choices": [{"message": {"content": '{"answer": "x"}'}}]}

    class _Client:
        def __init__(self, *a, **k):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def post(self, url, headers=None, json=None):
            sent.update(json)
            return _Resp()

    monkeypatch.setattr(llm.httpx, "Client", _Client)
    llm._fallback_call("m")("question", _Out, 5)
    assert '"answer"' in sent["messages"][0]["content"]
    assert sent["response_format"] == {"type": "json_object"}


def test_fallback_model_list_and_retired_model_skip(monkeypatch, chain):
    calls, behaviour = chain
    monkeypatch.setattr(agent_settings, "GEMINI_API_KEY", "")
    monkeypatch.setattr(agent_settings, "FALLBACK_LLM_MODEL", "gone:free, alive:free")
    seen = []

    def factory(model, *_provider):  # (model, base_url, api_key)
        def call(prompt, schema, timeout):
            seen.append(model)
            if model == "gone:free":
                req = httpx.Request("POST", "https://x")
                raise httpx.HTTPStatusError("404", request=req, response=httpx.Response(404, request=req))
            return "alive"
        return call

    monkeypatch.setattr(llm, "_fallback_call", factory)
    assert llm.generate_text("hi") == "alive"
    assert seen == ["gone:free", "alive:free"]  # 404 is not retried


def test_quota_failed_provider_is_skipped_during_cooldown(chain):
    calls, behaviour = chain
    behaviour["primary"] = [RuntimeError("429")]
    behaviour["secondary"] = ["first", "second"]
    assert llm.generate_text("a") == "first"
    assert llm.generate_text("b") == "second"
    assert calls == ["primary", "secondary", "secondary"]  # primary not re-tried within cooldown
