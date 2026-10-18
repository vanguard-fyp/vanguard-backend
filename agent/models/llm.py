"""LLM factory for the agent layer (Gemini first, OpenAI-compatible fallback).

Centralises client construction, structured (JSON) output and plain-text
generation so that no node ever talks to an SDK directly or hard-codes a model
name.

Provider chain
==============
Every call walks one ordered chain and stops at the first provider that answers:

1. ``GEMINI_MODEL_DEFAULT``           (skipped when ``GEMINI_API_KEY`` is empty)
2. ``GEMINI_MODEL_FALLBACK``          (skipped when equal to the default or no key)
3. ``FALLBACK_LLM_MODEL`` on ``FALLBACK_LLM_BASE_URL`` (any OpenAI-compatible
   API: OpenRouter, Groq, DeepSeek, xAI…; skipped when its key is empty)

Resilience policy (Req 1.14, 11.1):

* Quota / overload errors (HTTP 429, ``RESOURCE_EXHAUSTED``, 503
  ``UNAVAILABLE``) move to the NEXT provider immediately. Retrying the same
  exhausted quota only burns time.
* Other transient failures (timeouts, connection errors, 5xx, empty or invalid
  JSON) are retried on the same provider up to ``LLM_MAX_RETRIES`` times.
* Any exception type is handled (network errors from ``httpx`` included), so a
  failure in one provider never prevents the next from being tried.
* When every provider fails, :class:`LLMUnavailableError` is raised listing
  what was tried. Callers degrade explicitly; nothing is fabricated here.

:func:`last_used_model` reports which provider/model produced the most recent
answer in the current context, so callers can label output truthfully.

Clients are constructed lazily, so importing this module performs no network
or credential access.
"""

from __future__ import annotations

import json
import re
import time
from collections.abc import Callable
from contextvars import ContextVar
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, TypeVar

import httpx

if TYPE_CHECKING:
    from google import genai
from pydantic import BaseModel

from app.core.logger import logger
from agent.config.settings import agent_settings

T = TypeVar("T", bound=BaseModel)

_last_model: ContextVar[str | None] = ContextVar("vanguard_llm_last_model", default=None)

# Providers that just failed on quota/auth/unknown-model are skipped for a while
# instead of costing a round-trip on every call (process-local).
PROVIDER_COOLDOWN_SECONDS = 300
_cooldown_until: dict[str, float] = {}


def reset_cooldowns() -> None:
    _cooldown_until.clear()


class LLMUnavailableError(RuntimeError):
    """Every configured provider failed (or none is configured)."""


class _SkipProvider(Exception):
    """Quota / overload: stop retrying this provider and move to the next."""


@dataclass(frozen=True)
class _Provider:
    label: str  # e.g. "gemini:gemini-3.6-flash-lite"
    call: Callable[[str, type[BaseModel] | None, int | None], str]


# ---------------------------------------------------------------------------
# Configuration helpers
# ---------------------------------------------------------------------------
def _timeout_ms(timeout_seconds: int | None) -> int:
    """Resolve the per-request timeout (seconds) to the Gemini SDK unit (ms)."""
    seconds = timeout_seconds if timeout_seconds is not None else agent_settings.LLM_TIMEOUT_SECONDS
    return int(seconds * 1000)


def _timeout_s(timeout_seconds: int | None) -> float:
    return float(timeout_seconds if timeout_seconds is not None else agent_settings.LLM_TIMEOUT_SECONDS)


def _max_attempts(retries: int | None) -> int:
    """Attempts per provider = configured/overridden retries + 1 initial try."""
    r = retries if retries is not None else agent_settings.LLM_MAX_RETRIES
    return max(1, r + 1)


def is_configured() -> bool:
    """True when at least one provider has credentials."""
    return bool(agent_settings.GEMINI_API_KEY or _compat_providers())


def last_used_model() -> str | None:
    """Provider label (``gemini:<model>`` / ``fallback:<model>``) of the last answer."""
    return _last_model.get()


def _is_quota_error(exc: Exception) -> bool:
    """Errors a retry on the same provider cannot fix: quota, overload, auth, unknown model."""
    text = str(exc)
    code = getattr(exc, "code", None) or getattr(exc, "status_code", None)
    if isinstance(exc, httpx.HTTPStatusError):
        code = exc.response.status_code
    return code in (401, 403, 404, 429, 503) or any(
        marker in text for marker in ("429", "RESOURCE_EXHAUSTED", "UNAVAILABLE", "overloaded", "rate limit")
    )


_FENCE = re.compile(r"^\s*```(?:json)?\s*|\s*```\s*$", re.I)


def _strip_fences(text: str) -> str:
    """Remove markdown code fences some models wrap around JSON."""
    return _FENCE.sub("", text or "").strip()


# ---------------------------------------------------------------------------
# Gemini
# ---------------------------------------------------------------------------
def get_client(timeout: int | None = None) -> "genai.Client":
    """Build a ``google-genai`` client with a request timeout."""
    from google import genai
    from google.genai import types

    http_options = types.HttpOptions(timeout=_timeout_ms(timeout))
    return genai.Client(api_key=agent_settings.GEMINI_API_KEY, http_options=http_options)


def _gemini_call(model: str) -> Callable[[str, type[BaseModel] | None, int | None], str]:
    def call(prompt: str, schema: type[BaseModel] | None, timeout: int | None) -> str:
        from google.genai import types

        json_mode: dict[str, Any] = (
            {"response_mime_type": "application/json", "response_schema": schema} if schema else {}
        )
        config = types.GenerateContentConfig(
            http_options=types.HttpOptions(timeout=_timeout_ms(timeout)),
            **json_mode,
        )
        # Keep a reference: the SDK closes its HTTP client when the Client object
        # is garbage-collected, which can happen mid-call on a temporary.
        client = get_client(timeout=timeout)
        response = client.models.generate_content(model=model, contents=prompt, config=config)
        if schema is not None:
            parsed = getattr(response, "parsed", None)
            if isinstance(parsed, schema):
                return parsed.model_dump_json()
        text = response.text or ""
        if not text.strip():
            raise ValueError("Gemini returned an empty response")
        return text

    return call


# ---------------------------------------------------------------------------
# OpenAI-compatible fallback (OpenRouter, Groq, DeepSeek, xAI…)
# ---------------------------------------------------------------------------
def _fallback_models() -> list[str]:
    """``FALLBACK_LLM_MODEL`` may list several models, comma-separated, tried in order."""
    return [m.strip() for m in (agent_settings.FALLBACK_LLM_MODEL or "").split(",") if m.strip()]


def _fallback_call(
    model: str, base_url: str | None = None, api_key: str | None = None
) -> Callable[[str, type[BaseModel] | None, int | None], str]:
    def call(prompt: str, schema: type[BaseModel] | None, timeout: int | None) -> str:
        url = (base_url or agent_settings.FALLBACK_LLM_BASE_URL).rstrip("/")
        headers = {
            "Authorization": f"Bearer {api_key or agent_settings.FALLBACK_LLM_API_KEY}",
            "Content-Type": "application/json",
        }
        if schema is not None:
            # Unlike Gemini, these APIs do not take a schema object, so the schema
            # must be in the prompt or the model cannot know the required shape.
            system = (
                "Return ONLY one JSON object, with no prose and no markdown, that validates "
                "against this JSON Schema:\n" + json.dumps(schema.model_json_schema(), separators=(",", ":"))
            )
        else:
            system = "Follow the instructions in the user message."
        payload: dict[str, Any] = {
            "model": model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}],
            "temperature": 0.2,
        }
        if schema is not None:
            payload["response_format"] = {"type": "json_object"}
        with httpx.Client(timeout=_timeout_s(timeout)) as client:
            resp = client.post(f"{url}/chat/completions", headers=headers, json=payload)
            if resp.status_code == 400 and "response_format" in payload:
                # Some models reject response_format; the schema is in the prompt anyway.
                payload.pop("response_format")
                resp = client.post(f"{url}/chat/completions", headers=headers, json=payload)
            resp.raise_for_status()
            data = resp.json()
        choices = data.get("choices") or []
        content = (choices[0].get("message") or {}).get("content") if choices else None
        if not content or not str(content).strip():
            raise ValueError("Fallback provider returned an empty response")
        return str(content)

    return call


# ---------------------------------------------------------------------------
# Chain
# ---------------------------------------------------------------------------
def _compat_providers() -> list[tuple[str, str, str, list[str], list[str]]]:
    """OpenAI-compatible providers after Gemini, in ``LLM_FALLBACK_ORDER``.

    Each entry: ``(name, base_url, api_key, text_models, vision_models)``.
    Providers without an API key are skipped.
    """
    def split(v: str | None) -> list[str]:
        return [m.strip() for m in (v or "").split(",") if m.strip()]
    presets = {
        "groq": ("groq", agent_settings.GROQ_BASE_URL, agent_settings.GROQ_API_KEY,
                 split(agent_settings.GROQ_MODEL), split(agent_settings.GROQ_VISION_MODEL)),
        "openrouter": ("fallback", agent_settings.FALLBACK_LLM_BASE_URL, agent_settings.FALLBACK_LLM_API_KEY,
                       _fallback_models(), split(agent_settings.FALLBACK_VISION_MODEL)),
    }
    out = []
    for name in split(agent_settings.LLM_FALLBACK_ORDER or "groq,openrouter"):
        entry = presets.get(name.lower())
        if entry and entry[2]:
            out.append(entry)
    return out


def _providers(model: str | None, fast: bool = False) -> list[_Provider]:
    """Gemini first, then the OpenAI-compatible providers.

    ``fast=True`` puts the OpenAI-compatible providers (Groq answers in about a
    second) ahead of Gemini, for latency-sensitive callers such as the voice call.
    """
    gemini: list[_Provider] = []
    if agent_settings.GEMINI_API_KEY:
        seen: set[str] = set()
        for m in (model or agent_settings.GEMINI_MODEL_DEFAULT, agent_settings.GEMINI_MODEL_FALLBACK):
            if m and m not in seen:
                seen.add(m)
                gemini.append(_Provider(f"gemini:{m}", _gemini_call(m)))
    compat = [
        _Provider(f"{label}:{m}", _fallback_call(m, url, key))
        for label, url, key, models, _vision in _compat_providers()
        for m in models
    ]
    return compat + gemini if fast else gemini + compat


def _run_chain(
    prompt: str,
    schema: type[T] | None,
    *,
    model: str | None,
    timeout: int | None,
    retries: int | None,
    fast: bool = False,
) -> tuple[str | T, str]:
    providers = _providers(model, fast)
    if not providers:
        raise LLMUnavailableError("No LLM provider is configured (GEMINI_API_KEY, GROQ_API_KEY and FALLBACK_LLM_API_KEY are empty).")
    attempts = _max_attempts(retries)
    failures: list[str] = []
    now = time.monotonic()
    ready = [p for p in providers if _cooldown_until.get(p.label, 0.0) <= now]
    # If every provider is cooling down, try them all rather than fail without a call.
    for provider in ready or providers:
        for attempt in range(1, attempts + 1):
            try:
                raw = provider.call(prompt, schema, timeout)
                result: str | T = schema.model_validate_json(_strip_fences(raw)) if schema is not None else raw
                _last_model.set(provider.label)
                if failures:
                    logger.info("LLM answered by %s after: %s", provider.label, "; ".join(failures))
                return result, provider.label
            except Exception as exc:  # noqa: BLE001 — every failure must reach the next provider
                if _is_quota_error(exc):
                    _cooldown_until[provider.label] = time.monotonic() + PROVIDER_COOLDOWN_SECONDS
                    failures.append(f"{provider.label} quota/unavailable")
                    logger.warning("LLM %s hit quota/overload; trying next provider: %s", provider.label, exc)
                    break
                failures.append(f"{provider.label} attempt {attempt}: {type(exc).__name__}")
                logger.warning("LLM %s attempt %d/%d failed: %s", provider.label, attempt, attempts, exc)
    raise LLMUnavailableError("All LLM providers failed: " + "; ".join(failures))


def generate_structured(
    prompt: str,
    schema: type[T],
    *,
    model: str | None = None,
    timeout: int | None = None,
    retries: int | None = None,
    fast: bool = False,
) -> T:
    """Generate output validated against ``schema`` (first provider that succeeds).

    ``fast=True`` tries the quickest providers first (see :func:`_providers`).
    """
    result, _ = _run_chain(prompt, schema, model=model, timeout=timeout, retries=retries, fast=fast)
    return result  # type: ignore[return-value]


def _gemini_vision_call(model: str) -> Callable[[str, list[tuple[bytes, str]], type[BaseModel], int | None], str]:
    def call(prompt: str, images: list[tuple[bytes, str]], schema: type[BaseModel], timeout: int | None) -> str:
        from google.genai import types

        config = types.GenerateContentConfig(
            http_options=types.HttpOptions(timeout=_timeout_ms(timeout)),
            response_mime_type="application/json",
            response_schema=schema,
        )
        contents: list[Any] = [types.Part.from_bytes(data=data, mime_type=mime) for data, mime in images]
        contents.append(prompt)
        client = get_client(timeout=timeout)
        response = client.models.generate_content(model=model, contents=contents, config=config)
        parsed = getattr(response, "parsed", None)
        if isinstance(parsed, schema):
            return parsed.model_dump_json()
        if not (response.text or "").strip():
            raise ValueError("Gemini returned an empty response")
        return str(response.text)

    return call


def _fallback_vision_call(
    model: str, base_url: str | None = None, api_key: str | None = None
) -> Callable[[str, list[tuple[bytes, str]], type[BaseModel], int | None], str]:
    """OpenAI-compatible chat call with ``image_url`` data-URI parts."""

    def call(prompt: str, images: list[tuple[bytes, str]], schema: type[BaseModel], timeout: int | None) -> str:
        import base64

        url = (base_url or agent_settings.FALLBACK_LLM_BASE_URL).rstrip("/")
        headers = {
            "Authorization": f"Bearer {api_key or agent_settings.FALLBACK_LLM_API_KEY}",
            "Content-Type": "application/json",
        }
        system = (
            "Return ONLY one JSON object, with no prose and no markdown, that validates "
            "against this JSON Schema:\n" + json.dumps(schema.model_json_schema(), separators=(",", ":"))
        )
        content: list[dict[str, Any]] = [{"type": "text", "text": prompt}]
        for data, mime in images:
            uri = f"data:{mime};base64,{base64.b64encode(data).decode('ascii')}"
            content.append({"type": "image_url", "image_url": {"url": uri}})
        payload: dict[str, Any] = {
            "model": model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": content}],
            "temperature": 0.1,
            "response_format": {"type": "json_object"},
        }
        with httpx.Client(timeout=_timeout_s(timeout)) as client:
            resp = client.post(f"{url}/chat/completions", headers=headers, json=payload)
            if resp.status_code == 400:
                payload.pop("response_format")
                resp = client.post(f"{url}/chat/completions", headers=headers, json=payload)
            resp.raise_for_status()
            data = resp.json()
        choices = data.get("choices") or []
        text = (choices[0].get("message") or {}).get("content") if choices else None
        if not text or not str(text).strip():
            raise ValueError("Vision fallback returned an empty response")
        return str(text)

    return call


_VisionCall = Callable[[str, list[tuple[bytes, str]], type[BaseModel], int | None], str]


def _vision_providers() -> list[tuple[str, _VisionCall]]:
    chain: list[tuple[str, _VisionCall]] = []
    if agent_settings.GEMINI_API_KEY:
        for m in dict.fromkeys(m for m in (agent_settings.GEMINI_MODEL_DEFAULT, agent_settings.GEMINI_MODEL_FALLBACK) if m):
            chain.append((f"gemini:{m}", _gemini_vision_call(m)))
    for label, url, key, _models, vision in _compat_providers():
        for m in vision:
            chain.append((f"{label}:{m}", _fallback_vision_call(m, url, key)))
    return chain


def generate_structured_with_images(
    prompt: str,
    images: list[tuple[bytes, str]],
    schema: type[T],
    *,
    timeout: int | None = None,
) -> T:
    """Structured output from a prompt plus images (``(bytes, mime_type)`` pairs).

    Tries the Gemini models, then the image-capable OpenAI-compatible models in
    ``FALLBACK_VISION_MODEL``. Quota errors put a provider on cooldown and move
    on; an answer that does not validate against ``schema`` also moves on.
    Raises :class:`LLMUnavailableError` when no provider answers.
    """
    providers = _vision_providers()
    if not providers:
        raise LLMUnavailableError("No image-capable model configured (GEMINI_API_KEY / FALLBACK_VISION_MODEL).")
    failures: list[str] = []
    now = time.monotonic()
    ready = [p for p in providers if _cooldown_until.get(p[0], 0.0) <= now]
    for label, call in ready or providers:
        try:
            raw = call(prompt, images, schema, timeout)
            result = schema.model_validate_json(_strip_fences(raw))
            _last_model.set(label)
            if failures:
                logger.info("LLM vision answered by %s after: %s", label, "; ".join(failures))
            return result
        except Exception as exc:  # noqa: BLE001 — try the next provider
            if _is_quota_error(exc):
                _cooldown_until[label] = time.monotonic() + PROVIDER_COOLDOWN_SECONDS
            failures.append(f"{label}: {type(exc).__name__}")
            logger.warning("LLM vision %s failed: %s", label, exc)
    raise LLMUnavailableError("Image analysis unavailable: " + "; ".join(failures))


def generate_text(
    prompt: str,
    *,
    model: str | None = None,
    timeout: int | None = None,
    retries: int | None = None,
    fast: bool = False,
) -> str:
    """Generate plain text (first provider that succeeds)."""
    result, _ = _run_chain(prompt, None, model=model, timeout=timeout, retries=retries, fast=fast)
    return str(result)


__all__ = [
    "LLMUnavailableError",
    "generate_structured",
    "generate_structured_with_images",
    "generate_text",
    "get_client",
    "is_configured",
    "last_used_model",
    "reset_cooldowns",
]
