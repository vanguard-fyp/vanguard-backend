"""Emerging-hazard prediction helpers shared with the prediction scan.

* :func:`compute_hazard_score` — deterministic 0-100 score for a GDACS alert
  (alert level, proximity, exposure, hazard-specific corroboration).
* :func:`advisory_with_source` — LLM early-warning text with a deterministic,
  hazard-specific fallback; the LLM never decides whether a warning fires.
* :func:`predict_emerging` — incident-graph node; takes the strongest candidate
  from the same scan as the Hazard Predictions panel
  (app/services/intelligence/prediction_service.py), so both always agree.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from agent.config.settings import agent_settings
from agent.state.incident_state import IncidentState
from app.core.logger import logger
from app.services.system.settings_service import setting

__all__ = [
    "predict_emerging",
    "PREDICTED_STATUS",
    "PREDICTING_AGENT_SOURCE",
    "compute_hazard_score",
]

# Predicted incidents enter the normal lifecycle as Unverified (pending human
# confirmation). Their AI-predicted origin is carried in `source`, not status —
# incidents.status only allows the standard lifecycle values.
PREDICTED_STATUS = "Unverified"
PREDICTING_AGENT_SOURCE = "agent:incident-intelligence:predicted"

# GDACS alert level → base severity weight (0-1).
_ALERT_LEVEL_WEIGHT = {"red": 1.0, "orange": 0.65, "green": 0.3}


def _coord(value: object) -> float | None:
    try:
        return float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None


def _parse_when(when: object) -> datetime | None:
    """ISO 8601 or RFC 822 ("Thu, 15 Oct 2026 11:09:18 GMT", the GDACS pubDate) → aware datetime."""
    if not isinstance(when, str) or not when.strip():
        return None
    text = when.strip()
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        from email.utils import parsedate_to_datetime

        try:
            parsed = parsedate_to_datetime(text)
        except (TypeError, ValueError):
            return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def _hours_until(when: object) -> float | None:
    """Hours from now until ``when``; past → 0.0; unparseable → None."""
    parsed = _parse_when(when)
    if parsed is None:
        return None
    return max(0.0, (parsed - datetime.now(UTC)).total_seconds() / 3600.0)


def _hours_since(when: object) -> float | None:
    """Hours since ``when`` (negative for future times); unparseable → None."""
    parsed = _parse_when(when)
    return None if parsed is None else (datetime.now(UTC) - parsed).total_seconds() / 3600.0


def _distance_factor(distance_km: float, radius_km: float) -> float:
    """Linear proximity decay in [0,1]: 1 at the centroid, 0 at the radius edge."""
    if distance_km >= radius_km:
        return 0.0
    return 1.0 - (distance_km / radius_km)


def _population_factor(population: int | None) -> float:
    """Exposure weight in [0,1]; saturates at ~1,000,000 residents."""
    if not population or population <= 0:
        return 0.0
    return min(1.0, population / 1_000_000.0)


def _rainfall_factor(rain_24h_mm: float) -> float:
    """Weather corroboration in [0,1] from 24h rainfall vs MET thresholds."""
    heavy = float(setting("RAINFALL_HEAVY_MM_24H"))
    extreme = float(agent_settings.RAINFALL_EXTREME_MM_24H)
    if rain_24h_mm <= 0 or extreme <= heavy:
        return 0.0
    if rain_24h_mm >= extreme:
        return 1.0
    if rain_24h_mm <= heavy:
        return 0.5 * (rain_24h_mm / heavy)  # ramp 0 → 0.5 up to the heavy mark
    # heavy → extreme ramps 0.5 → 1.0
    return 0.5 + 0.5 * ((rain_24h_mm - heavy) / (extreme - heavy))


def compute_hazard_score(
    *,
    alert_level: str | None,
    distance_km: float,
    radius_km: float,
    population: int | None,
    rain_24h_mm: float,
    gdacs_affected: int | None,
    weather_factor: float | None = None,
    weather_applicable: bool = True,
) -> tuple[int, int]:
    """Deterministic hazard score and confidence, both ints in [0,100].

    Score = 100 * weighted sum of (severity, proximity, exposure, weather).
    Weights: severity .40, proximity .25, exposure .20, weather .15.
    Confidence reflects how many independent signals corroborate (alert level,
    weather, GDACS population estimate) plus proximity certainty.
    Identical inputs always yield identical outputs.

    ``weather_factor`` (0-1) replaces the rainfall factor with the hazard's own
    corroborating measurement (river rise, gusts, fire weather …). When no
    measurement applies to the hazard (``weather_applicable=False``, e.g.
    earthquakes) the other three weights are rescaled to sum to 1, so the hazard
    is not penalised for lacking a weather signal.
    """
    severity = _ALERT_LEVEL_WEIGHT.get((alert_level or "").strip().lower(), 0.3)
    proximity = _distance_factor(distance_km, radius_km)
    exposure = _population_factor(population)
    weather = (
        max(0.0, min(1.0, weather_factor)) if weather_factor is not None else _rainfall_factor(rain_24h_mm)
    )

    if weather_applicable:
        score = 100.0 * (
            0.40 * severity + 0.25 * proximity + 0.20 * exposure + 0.15 * weather
        )
    else:
        score = 100.0 * (0.40 * severity + 0.25 * proximity + 0.20 * exposure) / 0.85
    score_int = max(0, min(100, round(score)))

    # Confidence: proximity certainty + corroborating independent signals.
    corroboration = 0.0
    if weather_applicable:
        if alert_level:
            corroboration += 0.34
        if weather > 0.0:
            corroboration += 0.33
        if gdacs_affected and gdacs_affected > 0:
            corroboration += 0.33
    else:
        if alert_level:
            corroboration += 0.5
        if gdacs_affected and gdacs_affected > 0:
            corroboration += 0.5
    confidence = 100.0 * (0.5 * proximity + 0.5 * corroboration)
    confidence_int = max(0, min(100, round(confidence)))

    return score_int, confidence_int


def _advisory(signals: dict[str, Any]) -> str:
    """Stage B: LLM early-warning advisory, with a deterministic fallback."""
    return advisory_with_source(signals)[0]


def advisory_with_source(signals: dict[str, Any]) -> tuple[str, str]:
    """Advisory text plus where it came from: ``"llm"`` or ``"rule_fallback"``."""
    try:
        from agent.models.llm import generate_text
        from agent.prompts.disaster.early_warning import build_early_warning_prompt

        text = generate_text(build_early_warning_prompt(signals))
        if text and text.strip():
            return text.strip(), "llm"
    except Exception as exc:  # noqa: BLE001 — advisory must still be produced
        logger.warning("predict_emerging: advisory generation failed: %s", exc)

    return _rule_advisory(signals), "rule_fallback"


_RULE_PRECAUTIONS = {
    "flood": "Check river levels with JPS, pre-position boats at low-lying villages and prepare relief centres.",
    "flash_flood": "Warn residents near drains and underpasses, clear blocked drains and prepare to close low roads.",
    "earthquake": "Inspect critical buildings and bridges, prepare search-and-rescue teams and expect aftershocks.",
    "landslide": "Inspect slopes above roads and homes, close risky routes and prepare evacuation of hillside housing.",
    "storm": "Secure loose structures, clear drains and warn fishermen and outdoor workers.",
    "haze": "Advise limiting outdoor activity, distribute N95 masks to vulnerable groups and check school closures with DOE readings.",
    "fire": "Patrol hotspots, prepare fire breaks and water supply, and warn nearby residents about smoke.",
    "drought": "Check reservoir levels and plan water-tanker distribution.",
}


def _rule_advisory(signals: dict[str, Any]) -> str:
    from app.services.intelligence.hazard_evidence import hazard_family

    measured = []
    if signals.get("peak_aqi") is not None:
        measured.append(f"peak AQI {signals['peak_aqi']} ({signals.get('aqi_category')})")
    if signals.get("river_peak_vs_today") is not None:
        measured.append(f"river flow forecast at {signals['river_peak_vs_today']}× today")
    if signals.get("max_gust_kmh") is not None:
        measured.append(f"gusts up to {signals['max_gust_kmh']:.0f} km/h")
    if signals.get("rainfall_24h_mm"):
        measured.append(f"{signals['rainfall_24h_mm']} mm rain in 24 h")
    if signals.get("worst_indicator"):
        measured.append(f"{signals.get('worst_station')} at {signals['worst_indicator']} level "
                        f"({signals.get('river_level_m')} m, alert {signals.get('alert_level_m')} m)")
    if signals.get("gauge_rain_last_hour_mm"):
        measured.append(f"{signals['gauge_rain_last_hour_mm']} mm in the last hour at {signals.get('worst_station')}")
    family = hazard_family(signals.get("hazard_type"))
    observed = signals.get("basis") == "observed"
    return (
        f"{'Observed now (JPS gauges)' if observed else 'Early warning'}: possible "
        f"{signals.get('hazard_type') or 'hazard'} "
        f"affecting {signals.get('district')}, {signals.get('state')} "
        f"(~{signals.get('population') or 'unknown'} residents)"
        + ("" if observed else f" within {signals.get('projected_within_hours')} h")
        + (f" — {', '.join(measured)}" if measured else "")
        + ". "
        + _RULE_PRECAUTIONS.get(family, "Monitor conditions, pre-position response assets, and advise residents to prepare.")
    )


def predict_emerging(state: IncidentState) -> IncidentState:
    """Flag the strongest current early warning as a predicted incident.

    Uses the same scan as the Hazard Predictions panel
    (prediction_service.compute_all_candidates: GDACS alerts with hazard-specific
    corroboration, plus the forecast watch and haze scan), so the incident graph
    and the panel always agree. Returns state unchanged when nothing qualifies.
    """
    try:
        from app.services.intelligence.prediction_service import compute_all_candidates

        candidates, _ = compute_all_candidates()
    except Exception as exc:  # noqa: BLE001
        logger.warning("predict_emerging: scan failed: %s", exc)
        return state
    if not candidates:
        return state
    best = max(candidates, key=lambda c: (c.get("hazard_score") or 0, c.get("confidence") or 0))
    signals = {**(best.get("signals") or {}), "hazard_type": best.get("hazard_type"), "district": best.get("district"),
               "state": best.get("state"), "population": best.get("exposed_population"),
               "projected_within_hours": best.get("projected_within_hours")}
    state["predicted_incident"] = {
        "status": PREDICTED_STATUS,
        "source": PREDICTING_AGENT_SOURCE,
        "disaster_type": best.get("hazard_type"),
        "hazard_code": None,
        "severity": None,
        "lat": best.get("lat"),
        "lng": best.get("lng"),
        "state": best.get("state"),
        "district": best.get("district"),
        "administrative_area_id": best.get("administrative_area_id"),
        "affected_population": best.get("exposed_population"),
        "distance_to_population_km": signals.get("distance_km"),
        "projected_within_hours": best.get("projected_within_hours"),
        "hazard_score": best.get("hazard_score"),
        "confidence": best.get("confidence"),
        "rainfall_24h_mm": signals.get("rainfall_24h_mm"),
        "title": f"Predicted {best.get('hazard_type') or 'hazard'} near {best.get('district')}",
        "description": _advisory(signals),
        "prediction_basis": best.get("prediction_key"),
        "source_alert_id": best.get("prediction_key"),
    }
    logger.info("predict_emerging: flagged %s (score=%s)", best.get("prediction_key"), best.get("hazard_score"))
    return state
