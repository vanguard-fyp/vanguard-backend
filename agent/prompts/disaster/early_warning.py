"""Prompt builder for the predicted-incident early-warning advisory.

The LLM is used ONLY to turn the already-computed, deterministic hazard signals
into a human-readable early-warning rationale and advisory — it never decides
whether the hazard fires (Stage A code does that) and never invents figures.
"""

from __future__ import annotations

from typing import Any


def build_early_warning_prompt(signals: dict[str, Any]) -> str:
    """Compose the advisory prompt from the computed Stage-A signals.

    ``signals`` carries only facts already derived in code: hazard type, nearest
    district + its population, distance, GDACS alert level, rainfall accumulation,
    the computed score and confidence, and the projection window.
    """
    lines = [
        "You are the Vanguard early-warning advisor for Malaysian disaster "
        "operations. Using ONLY the facts below, write a concise early-warning "
        "advisory for emergency officers. Do not invent numbers, locations, or "
        "hazards that are not given. State the hazard, the district at risk, the "
        "population exposed, and 2-3 immediate precautionary actions.",
        "",
        "COMPUTED HAZARD SIGNALS (deterministic, do not recompute):",
        f"- Hazard type: {signals.get('hazard_type')}",
        f"- District at risk: {signals.get('district')}, {signals.get('state')}",
        f"- District population: {signals.get('population')}",
        f"- Distance of hazard to district centre: {signals.get('distance_km')} km",
        f"- GDACS alert level: {signals.get('alert_level')}",
        f"- Projected within (hours): {signals.get('projected_within_hours')}",
        *_hazard_lines(signals),
        f"- Computed hazard score (0-100): {signals.get('score')}",
        f"- Confidence (0-100): {signals.get('confidence')}",
        "",
        "Tailor the precautions to this hazard (e.g. masks and limiting outdoor "
        "activity for haze, moving to higher ground for floods, securing objects "
        "for strong wind, fire breaks for forest fire).",
        "Respond with a short advisory paragraph (max ~120 words) followed by a "
        "line 'Recommended disaster level: <Level 1: District|Level 2: State|"
        "Level 3: Federal>' chosen from the score and population exposed.",
    ]
    return "\n".join(lines)


# Hazard-specific measurements (only those present are shown; none are defaulted).
_HAZARD_SIGNAL_LABELS: tuple[tuple[str, str], ...] = (
    ("rainfall_24h_mm", "Forecast 24 h rainfall (mm)"),
    ("river_peak_vs_today", "River discharge forecast peak vs today (×)"),
    ("river_peak_m3s", "River discharge forecast peak (m³/s)"),
    ("max_gust_kmh", "Max forecast wind gust (km/h)"),
    ("hot_dry_hours", "Hot-dry hours in window (RH ≤ 50 %, ≥ 30 °C)"),
    ("rain_past_7d_plus_forecast_mm", "Rain past 7 days + forecast (mm)"),
    ("peak_aqi", "Peak forecast AQI"),
    ("aqi_category", "AQI category"),
    ("peak_pm25_24h_ugm3", "Peak 24 h mean PM2.5 (µg/m³)"),
    ("peak_at", "Peak time"),
    ("basis", "Basis (observed = measured now by JPS gauges, not forecast)"),
    ("worst_station", "JPS station with the worst reading"),
    ("worst_indicator", "JPS river level status at that station"),
    ("river_level_m", "River level now (m)"),
    ("alert_level_m", "JPS alert level at that station (m)"),
    ("danger_level_m", "JPS danger level at that station (m)"),
    ("stations_at_alert", "JPS river stations at alert or above"),
    ("gauge_rain_last_hour_mm", "Rain measured in the last hour (mm)"),
    ("gauge_rain_today_mm", "Rain measured since midnight (mm)"),
    ("districts_affected", "Districts affected"),
    ("corroboration", "Corroborating evidence used"),
)


def _hazard_lines(signals: dict[str, Any]) -> list[str]:
    return [f"- {label}: {signals[key]}" for key, label in _HAZARD_SIGNAL_LABELS if signals.get(key) is not None]


__all__ = ["build_early_warning_prompt"]
