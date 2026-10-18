"""Incident node 1: ``collect`` (deterministic, no LLM).

Normalises ``state['raw_input']`` and asserts the report source belongs to one
of the five accepted categories (``citizen``, ``official``, ``weather``,
``external``, ``social``). Common variants (e.g. ``public`` → ``citizen``,
``gov`` → ``official``) are mapped to their canonical category. When the source
cannot be resolved, the incident is marked ``pending`` (rejected for intake) and
the reason is recorded in ``state['errors']`` (Req 1.2).

Pure code: no network, no LLM. This node is fully importable and runnable
without any API key or network access.
"""

from __future__ import annotations

from typing import Any

from agent.state.incident_state import IncidentState

__all__ = ["collect", "ACCEPTED_SOURCES"]

# The five canonical report-source categories (Req 1.2).
ACCEPTED_SOURCES: tuple[str, ...] = (
    "citizen",
    "official",
    "weather",
    "external",
    "social",
)

# Common variants mapped onto their canonical category. Keys are lower-cased.
_SOURCE_ALIASES: dict[str, str] = {
    # citizen reports
    "citizen": "citizen",
    "public": "citizen",
    "resident": "citizen",
    "community": "citizen",
    "user": "citizen",
    "app": "citizen",
    "mobile": "citizen",
    # official / government / agency
    "official": "official",
    "gov": "official",
    "government": "official",
    "agency": "official",
    "authority": "official",
    "responder": "official",
    "operator": "official",
    # weather services / meteorological feeds
    "weather": "weather",
    "met": "weather",
    "meteorology": "weather",
    "metmalaysia": "weather",
    "forecast": "weather",
    "sensor": "weather",
    # external feeds (GDACS, partner APIs, news)
    "external": "external",
    "gdacs": "external",
    "feed": "external",
    "partner": "external",
    "news": "external",
    "api": "external",
    # social media
    "social": "social",
    "social_media": "social",
    "socialmedia": "social",
    "twitter": "social",
    "x": "social",
    "facebook": "social",
    "fb": "social",
    "instagram": "social",
    "whatsapp": "social",
}


def _canonical_source(raw_source: object) -> str | None:
    """Return the canonical category for ``raw_source`` or ``None`` if unknown."""
    if not isinstance(raw_source, str):
        return None
    needle = raw_source.strip().lower().replace("-", "_").replace(" ", "_")
    if not needle:
        return None
    return _SOURCE_ALIASES.get(needle)


def collect(state: IncidentState) -> IncidentState:
    """Normalise raw input and validate the report source category.

    Resolves the source from ``state['source']`` (falling back to
    ``raw_input['source']``) to one of the five accepted categories, accepting
    common variants. On success the canonical source is written back to
    ``state['source']`` and ``raw_input['source']``. On failure the incident is
    marked ``status='pending'`` and a reason is appended to ``state['errors']``
    so no further intake proceeds (Req 1.2).

    Args:
        state: Incident state carrying ``raw_input`` and optionally ``source``.

    Returns:
        The same ``state`` with a normalised ``raw_input``/``source`` and, on an
        unresolved source, ``status='pending'`` plus a recorded error.
    """
    raw_input = state.get("raw_input")
    if not isinstance(raw_input, dict):
        raw_input = dict[str, Any]()
    else:
        # Shallow copy so we never mutate the caller's original dict in place.
        raw_input = dict(raw_input)
    state["raw_input"] = raw_input

    errors: list[str] = list(state.get("errors") or [])

    # Prefer an explicit top-level source, else fall back to the raw payload.
    declared = state.get("source")
    if declared is None:
        declared = raw_input.get("source")

    canonical = _canonical_source(declared)
    if canonical is None:
        reason = (
            f"collect: unrecognised report source {declared!r}; "
            f"must be one of {', '.join(ACCEPTED_SOURCES)}"
        )
        errors.append(reason)
        state["errors"] = errors
        state["status"] = "pending"
        return state

    # Normalise the source onto both the state and the raw payload.
    state["source"] = canonical
    raw_input["source"] = canonical
    state["errors"] = errors
    return state
