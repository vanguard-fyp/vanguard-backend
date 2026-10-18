"""Incident scoped-insight pre-filter (pure code, NEVER LLM) — Req 1.12, 1.13.

Mobile clients request AI insights for local or global incidents. Before any
LLM call, this module reduces a list of incidents to only those that qualify as
Scoped_Insights, so excluded incidents never reach the model (Req 1.13).

An incident qualifies when **either** branch holds:

1. **Critical-active**: its ``status`` is active (not Resolved/Rejected/Archived)
   AND its ``severity`` is at or above the critical threshold
   (``agent_settings.CRITICAL_SEVERITY_THRESHOLD``); or
2. **In-scope**: its location falls within the client's requested scope — a
   centre ``lat``/``lng`` plus ``radius_km`` (Haversine via ``gis``), and/or a
   requested ``state``/``district`` match.

Everything that matches neither branch is dropped. The decision is entirely
rule-based: no network and no LLM, so this module is importable and runnable
without an API key. The only external touch is the pure-code Haversine helper
``agent.tools.gis.calculate_distance``.
"""

from __future__ import annotations

from typing import Any

from agent.config.settings import agent_settings
from agent.state.incident_state import IncidentState
from agent.tools.gis import calculate_distance

__all__ = ["scope_filter", "scope_filter_node", "is_active_status"]

# Terminal / non-active statuses that disqualify an incident from the
# "critical-active" branch (case-insensitive match). Everything else counts as
# active (Verified, Pending, In Progress, AI-Predicted, ...).
_INACTIVE_STATUSES: frozenset[str] = frozenset(
    {"resolved", "rejected", "archived"}
)

# Severity labels ordered from least to most severe. The critical threshold is
# read from config (never hard-coded) and compared by rank, so "at or above the
# critical threshold" works even if the threshold is lowered in config.
_SEVERITY_RANK: dict[str, int] = {
    "low": 0,
    "medium": 1,
    "moderate": 1,
    "high": 2,
    "severe": 3,
    "critical": 3,
}


def _norm(value: object) -> str:
    """Lower-cased, stripped string form of ``value`` (``""`` when unusable)."""
    if not isinstance(value, str):
        return ""
    return value.strip().lower()


def is_active_status(status: object) -> bool:
    """True when ``status`` is an active (non-terminal) incident status."""
    norm = _norm(status)
    if not norm:
        # An unknown/absent status is treated as active so we never silently
        # drop a live incident on a missing field.
        return True
    return norm not in _INACTIVE_STATUSES


def _severity_rank(severity: object) -> int | None:
    """Rank for ``severity`` using the known ladder, or ``None`` if unknown."""
    return _SEVERITY_RANK.get(_norm(severity))


def _meets_critical_threshold(severity: object) -> bool:
    """True when ``severity`` is at or above the configured critical threshold."""
    threshold_rank = _severity_rank(agent_settings.CRITICAL_SEVERITY_THRESHOLD)
    if threshold_rank is None:
        # Threshold not on the known ladder — fall back to an exact match so a
        # custom label still filters sensibly.
        return _norm(severity) == _norm(agent_settings.CRITICAL_SEVERITY_THRESHOLD)
    rank = _severity_rank(severity)
    return rank is not None and rank >= threshold_rank


def _coord(value: object) -> float | None:
    """Parse ``value`` into a float, or ``None`` if it is not numeric."""
    try:
        return float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None


def _incident_latlng(incident: dict[str, Any]) -> tuple[float | None, float | None]:
    """Pull (lat, lng) from an incident dict, checking a nested ``location``."""
    lat = incident.get("lat")
    lng = incident.get("lng")
    location = incident.get("location")
    if (lat is None or lng is None) and isinstance(location, dict):
        lat = location.get("lat") if lat is None else lat
        lng = location.get("lng") if lng is None else lng
    return _coord(lat), _coord(lng)


def _incident_region(incident: dict[str, Any], key: str) -> str:
    """Fetch a region field (``state``/``district``) from top level or location."""
    value = incident.get(key)
    if value is None:
        location = incident.get("location")
        if isinstance(location, dict):
            value = location.get(key)
    return _norm(value)


def _in_requested_scope(incident: dict[str, Any], scope: dict[str, Any]) -> bool:
    """True when the incident's location falls within the requested scope.

    ``scope`` may carry any of:
      - ``lat`` + ``lng`` + ``radius_km``: a geographic circle, matched via the
        pure-code Haversine distance; and/or
      - ``state`` and/or ``district``: region equality (case-insensitive).

    A scope with no usable constraint matches nothing (so the critical-active
    branch alone decides). Any single satisfied constraint puts the incident in
    scope.
    """
    center_lat = _coord(scope.get("lat"))
    center_lng = _coord(scope.get("lng"))
    radius_km = _coord(scope.get("radius_km"))
    if center_lat is not None and center_lng is not None and radius_km is not None:
        inc_lat, inc_lng = _incident_latlng(incident)
        if inc_lat is not None and inc_lng is not None:
            distance = calculate_distance(center_lat, center_lng, inc_lat, inc_lng)
            if distance <= radius_km:
                return True

    want_state = _norm(scope.get("state"))
    if want_state and _incident_region(incident, "state") == want_state:
        return True

    want_district = _norm(scope.get("district"))
    if want_district and _incident_region(incident, "district") == want_district:
        return True

    return False


def scope_filter(incidents: list[dict[str, Any]], scope: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """Keep only incidents that qualify as Scoped_Insights (Req 1.12, 1.13).

    An incident is kept when it is **active AND at/above the critical severity
    threshold**, OR when its location falls **within the requested scope**. All
    other incidents are excluded so they never reach the LLM. Pure code — no
    network, no LLM. The threshold is read from config, not hard-coded.

    Args:
        incidents: Candidate incident dicts (each may carry ``status``,
            ``severity``, ``lat``/``lng`` or a nested ``location``, ``state``,
            ``district``).
        scope: Optional requested scope with any of ``lat``/``lng``/
            ``radius_km`` and/or ``state``/``district``.

    Returns:
        A new list containing only the qualifying incidents, preserving input
        order. Non-dict entries are skipped.
    """
    scope_dict = scope if isinstance(scope, dict) else None
    kept: list[dict[str, Any]] = []
    for incident in incidents:
        if not isinstance(incident, dict):
            continue

        critical_active = is_active_status(
            incident.get("status")
        ) and _meets_critical_threshold(incident.get("severity"))

        in_scope = (
            _in_requested_scope(incident, scope_dict)
            if scope_dict is not None
            else False
        )

        if critical_active or in_scope:
            kept.append(incident)
    return kept


def scope_filter_node(state: IncidentState) -> IncidentState:
    """Graph wrapper: pre-filter ``state['insight_incidents']`` before any LLM.

    Reads the candidate incidents from ``state['insight_incidents']`` and the
    optional requested scope from ``state['insight_scope']``, applies
    :func:`scope_filter`, and writes the surviving incidents back to
    ``state['scoped_incidents']``. This runs **before** any LLM insight call so
    excluded incidents never reach the model (Req 1.13).

    Args:
        state: Incident state carrying ``insight_incidents`` (list) and
            optionally ``insight_scope`` (dict).

    Returns:
        The same ``state`` with ``scoped_incidents`` set to the filtered list.
    """
    candidates = state.get("insight_incidents")
    incidents = list(candidates) if isinstance(candidates, list) else []
    scope = state.get("insight_scope")
    state["scoped_incidents"] = scope_filter(
        incidents, scope if isinstance(scope, dict) else None
    )
    return state
