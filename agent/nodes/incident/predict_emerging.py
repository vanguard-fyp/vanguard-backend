"""Emerging-hazard prediction: two-stage detector for early disaster warning.

Stage A — deterministic hazard scoring (pure code, no LLM):
  For each active GDACS alert, resolve the nearest/containing administrative
  district (real centroid + population from the administrative_areas table, via
  administrative_area_service — no static centroid list). Combine, with a
  documented formula, into a 0-100 hazard score and a 0-100 confidence:
    * GDACS alert level (Green/Orange/Red)  → base severity weight
    * distance decay to the district centre → proximity weight
    * district population exposed           → exposure weight
    * Open-Meteo 24h rainfall accumulation  → weather corroboration
    * GDACS affected-population estimate     → corroboration
  A predicted incident fires when score >= PREDICTION_SCORE_THRESHOLD and the
  hazard is projected within PREDICTION_WINDOW_HOURS.

Stage B — LLM advisory (reasoning only):
  When Stage A fires, the LLM turns the computed signals into a human-readable
  early-warning advisory + recommended disaster level. The LLM never decides
  whether to fire and never invents figures. On any LLM failure a deterministic
  fallback advisory is used, so the warning still goes out.

All thresholds/weights come from agent/config/settings.py.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from agent.config.settings import agent_settings
from agent.state.incident_state import IncidentState
from app.core.logger import logger
from app.services import administrative_area_service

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


def _hours_until(when: object) -> float | None:
    """Hours from now until ISO/RFC ``when``; past → 0.0; unparseable → None."""
    if not isinstance(when, str) or not when.strip():
        return None
    text = when.strip().replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return max(0.0, (parsed - datetime.now(UTC)).total_seconds() / 3600.0)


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
    heavy = agent_settings.RAINFALL_HEAVY_MM_24H
    extreme = agent_settings.RAINFALL_EXTREME_MM_24H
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


def _weather_signal(lat: float, lng: float, window_hours: int) -> float:
    """Best-effort peak 24h rainfall (mm) at a point; 0.0 on any failure."""
    try:
        from agent.tools.weather import get_forecast

        forecast = get_forecast(lat, lng, hours=window_hours)
        if forecast is not None:
            return float(getattr(forecast, "max_precip_24h_mm", 0.0) or 0.0)
    except Exception as exc:  # noqa: BLE001 — weather is corroboration only
        logger.warning("predict_emerging: forecast lookup failed: %s", exc)
    return 0.0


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
    family = hazard_family(signals.get("hazard_type"))
    return (
        f"Early warning: possible {signals.get('hazard_type') or 'hazard'} "
        f"affecting {signals.get('district')}, {signals.get('state')} "
        f"(~{signals.get('population') or 'unknown'} residents) within "
        f"{signals.get('projected_within_hours')} h"
        + (f" — {', '.join(measured)}" if measured else "")
        + ". "
        + _RULE_PRECAUTIONS.get(family, "Monitor conditions, pre-position response assets, and advise residents to prepare.")
    )


def _build_predicted_incident(
    alert: dict, area: dict, signals: dict[str, Any]
) -> dict:
    """Assemble the predicted-incident payload for the graph to persist."""
    return {
        "status": PREDICTED_STATUS,
        "source": PREDICTING_AGENT_SOURCE,
        "disaster_type": alert.get("hazardType"),
        "hazard_code": alert.get("hazardCode"),
        "severity": alert.get("severity"),
        "lat": signals["hazard_lat"],
        "lng": signals["hazard_lng"],
        "state": area.get("state"),
        "district": area.get("district"),
        "administrative_area_id": area.get("id"),
        "affected_population": area.get("population"),
        "distance_to_population_km": signals["distance_km"],
        "projected_within_hours": signals["projected_within_hours"],
        "hazard_score": signals["score"],
        "confidence": signals["confidence"],
        "rainfall_24h_mm": signals["rainfall_24h_mm"],
        "title": f"Predicted {alert.get('hazardType') or 'hazard'} near {area.get('district')}",
        "description": _advisory(signals),
        "prediction_basis": "two-stage-detector",
        "source_alert_id": alert.get("id") or alert.get("eventId"),
    }


def predict_emerging(state: IncidentState) -> IncidentState:
    """Flag a new AI-predicted incident when Stage A scoring crosses threshold.

    For each active GDACS alert, resolve the affected district via
    administrative_area_service, compute the deterministic hazard score, and —
    when score >= threshold and projected within the window — build a predicted
    incident (with an LLM advisory) in state['predicted_incident']. The highest
    scoring candidate wins. Returns state unchanged when nothing qualifies.
    """
    radius_km = float(agent_settings.PREDICTION_RADIUS_KM)
    window_hours = int(agent_settings.PREDICTION_WINDOW_HOURS)
    threshold = int(agent_settings.PREDICTION_SCORE_THRESHOLD)

    try:
        from agent.tools.disaster import get_active_alerts

        alerts = get_active_alerts()
    except Exception as exc:  # noqa: BLE001 — tool is resilient, but be safe
        logger.warning("predict_emerging: get_active_alerts failed: %s", exc)
        alerts = []

    best_payload: dict | None = None
    best_score = -1

    for alert in alerts:
        if not isinstance(alert, dict):
            continue
        hazard_lat = _coord(alert.get("lat"))
        hazard_lng = _coord(alert.get("lng"))
        if hazard_lat is None or hazard_lng is None:
            continue

        # Resolve the district (real centroid/population; point-in-polygon or
        # nearest-centroid) — no static list.
        area = administrative_area_service.resolve_area_for_point(hazard_lat, hazard_lng)
        if area is None:
            continue

        clat = _coord(area.get("centroid_lat"))
        clng = _coord(area.get("centroid_lng"))
        distance_km = (
            administrative_area_service._haversine_km(hazard_lat, hazard_lng, clat, clng)
            if clat is not None and clng is not None
            else 0.0
        )
        if distance_km > radius_km:
            continue

        hours_ahead = _hours_until(alert.get("date"))
        if hours_ahead is not None and hours_ahead > float(window_hours):
            continue  # outside the projection window

        rain_24h = _weather_signal(hazard_lat, hazard_lng, window_hours)
        gdacs_affected = alert.get("affectedPopulation")

        score, confidence = compute_hazard_score(
            alert_level=alert.get("alertLevel"),
            distance_km=distance_km,
            radius_km=radius_km,
            population=area.get("population"),
            rain_24h_mm=rain_24h,
            gdacs_affected=gdacs_affected if isinstance(gdacs_affected, int) else None,
        )

        if score < threshold:
            continue  # Stage A gate

        if score > best_score:
            best_score = score
            signals = {
                "hazard_type": alert.get("hazardType"),
                "hazard_lat": hazard_lat,
                "hazard_lng": hazard_lng,
                "state": area.get("state"),
                "district": area.get("district"),
                "population": area.get("population"),
                "distance_km": round(distance_km, 2),
                "alert_level": alert.get("alertLevel"),
                "projected_within_hours": None if hours_ahead is None else round(hours_ahead, 1),
                "rainfall_24h_mm": round(rain_24h, 1),
                "wind_kmh": None,
                "score": score,
                "confidence": confidence,
            }
            best_payload = _build_predicted_incident(alert, area, signals)

    if best_payload is not None:
        state["predicted_incident"] = best_payload
        logger.info(
            "predict_emerging: flagged AI-predicted incident in %s (score=%d, "
            "threshold=%d, confidence=%d)",
            best_payload.get("district"),
            best_score,
            threshold,
            best_payload.get("confidence"),
        )

    return state
