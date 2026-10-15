"""Deterministic (pure-code) stage of the incident analysis pipeline.

Nothing in this module calls a network service or a language model; every
function is a pure function of its arguments so it can be unit-tested and
audited. Each formula and assumption is documented next to its constants and
is also copied into the persisted assessment (``assumptions``) so the UI can
show *how* a number was produced.
"""

from __future__ import annotations

import math
from typing import Any

from app.services.system.settings_service import setting
from app.services.intelligence.contract import (
    EXPOSURE_MODEL_VERSION,
    AccessBlock,
    AccessConstraint,
    ForecastBlock,
    ForecastPoint,
    PopulationBlock,
    SuggestedTeam,
)

# ---------------------------------------------------------------------------
# Fact provenance
# ---------------------------------------------------------------------------
FACT_FIELDS: tuple[str, ...] = (
    "severity",
    "affected_population",
    "casualties_count",
    "infrastructure_damage",
    "accessibility_score",
    "weather_condition",
)
VERIFICATION_STATES = ("reported", "verified", "disputed", "unknown")


def fact_state(incident: dict[str, Any], field: str) -> str:
    """Return the verification state of an incident fact.

    Fields missing from ``incidents.field_verification`` are treated as
    ``reported`` (legacy rows predate the column). A null value is ``unknown``.
    """
    fv = incident.get("field_verification")
    state = fv.get(field) if isinstance(fv, dict) else None
    if state in VERIFICATION_STATES:
        return str(state)
    if incident.get(field) is None:
        return "unknown"
    return "reported"


def usable_fact(incident: dict[str, Any], field: str) -> Any | None:
    """Value of a fact if it may be used for scoring (not unknown/disputed)."""
    if fact_state(incident, field) in ("unknown", "disputed"):
        return None
    return incident.get(field)


# ---------------------------------------------------------------------------
# Exposure model (exposure-v1)
# ---------------------------------------------------------------------------
# Characteristic impact radius (km) at "High" severity for each hazard. These
# are planning assumptions for a first-order exposure estimate, NOT hazard
# footprints; they are shown to the officer in the assessment.
HAZARD_BASE_RADIUS_KM: dict[str, float] = {
    "flood": 2.0,
    "flash flood": 1.5,
    "landslide": 0.5,
    "forest fire": 2.0,
    "severe storm": 3.0,
    "haze": 10.0,
    "earthquake": 10.0,
    "industrial accident": 1.0,
    "building collapse": 0.3,
    "other": 1.0,
}
SEVERITY_RADIUS_MULTIPLIER: dict[str, float] = {
    "critical": 1.5,
    "high": 1.0,
    "medium": 0.7,
    "low": 0.4,
}
# Hazards whose short-term evolution is driven by rainfall; only these get a
# forecast trajectory (other hazards have no forecast driver in this system).
RAINFALL_DRIVEN_HAZARDS: frozenset[str] = frozenset(
    {"flood", "flash flood", "landslide", "severe storm"}
)
FORECAST_HORIZONS_HOURS: tuple[int, ...] = (0, 3, 6, 12, 24, 48, 72)


def impact_radius_km(hazard: str | None, severity: str | None) -> float | None:
    """Planning impact radius = base(hazard) × multiplier(severity). None if unknown hazard."""
    base = HAZARD_BASE_RADIUS_KM.get((hazard or "").strip().lower())
    if base is None:
        # Fall back to the hazard family (e.g. "Drought", "Tropical Cyclone").
        from app.services.intelligence.hazard_evidence import FAMILY_RADIUS_KM, hazard_family

        base = FAMILY_RADIUS_KM.get(hazard_family(hazard)) if hazard else None
    if base is None:
        return None
    mult = SEVERITY_RADIUS_MULTIPLIER.get((severity or "").strip().lower(), 1.0)
    return round(base * mult, 3)


def estimate_exposed_population(
    *,
    district_population: int | None,
    district_area_km2: float | None,
    radius_km: float | None,
) -> int | None:
    """Areal-density exposure: density × π r², capped at the district population.

    ``density = district_population / district_area_km2`` (DOSM population over
    PLANMalaysia boundary area). Returns None when any input is unavailable —
    the caller must then report the estimate as unavailable rather than guess.
    """
    if not district_population or district_population <= 0:
        return None
    if not district_area_km2 or district_area_km2 <= 0 or radius_km is None or radius_km <= 0:
        return None
    density = district_population / district_area_km2
    exposed = density * math.pi * radius_km**2
    return int(min(district_population, round(exposed)))


def build_population_block(
    incident: dict[str, Any],
    area: dict[str, Any] | None,
    resolution: str,
    area_km2: float | None,
) -> PopulationBlock:
    reported_pop = usable_fact(incident, "affected_population")
    reported_cas = usable_fact(incident, "casualties_count")
    reported_pop_i = int(reported_pop) if isinstance(reported_pop, (int, float)) and reported_pop > 0 else None
    reported_cas_i = int(reported_cas) if isinstance(reported_cas, (int, float)) and reported_cas >= 0 else None

    radius = impact_radius_km(incident.get("type"), usable_fact(incident, "severity"))
    if area is None:
        return PopulationBlock(
            status="insufficient_evidence",
            reported_affected_population=reported_pop_i,
            reported_casualties=reported_cas_i,
            impact_radius_km=radius,
            resolution=resolution,
            note="Incident location could not be matched to a canonical administrative area.",
        )
    pop = area.get("population")
    estimate = estimate_exposed_population(
        district_population=int(pop) if pop is not None else None,
        district_area_km2=area_km2,
        radius_km=radius,
    )
    missing: list[str] = []
    if pop is None:
        missing.append("district population")
    if area_km2 is None:
        missing.append("district boundary area")
    if radius is None:
        missing.append("impact radius for this hazard type")
    return PopulationBlock(
        status="ok" if estimate is not None else "insufficient_evidence",
        reported_affected_population=reported_pop_i,
        reported_casualties=reported_cas_i,
        estimated_exposed_population=estimate,
        method=(
            f"{EXPOSURE_MODEL_VERSION}: district density (DOSM population / PLANMalaysia "
            "boundary area) × π × impact_radius²; capped at district population"
        ),
        district_population=int(pop) if pop is not None else None,
        district_population_year=area.get("population_year"),
        district_area_km2=round(area_km2, 2) if area_km2 else None,
        impact_radius_km=radius,
        administrative_area_id=str(area.get("id")) if area.get("id") else None,
        district=area.get("district"),
        state=area.get("state"),
        resolution=resolution,
        note=("Unavailable: missing " + ", ".join(missing)) if missing else None,
    )


def cumulative_precip_at(precip_mm: list[float], hour_offset: int) -> float | None:
    """Sum of hourly precipitation over the first ``hour_offset`` hours.

    Returns None when the series does not cover the horizon (never extrapolates).
    Hour 0 is 0 mm by definition.
    """
    if hour_offset == 0:
        return 0.0
    if hour_offset > len(precip_mm):
        return None
    return round(sum(precip_mm[:hour_offset]), 2)


def build_forecast_block(
    *,
    hazard: str | None,
    exposed_now: int | None,
    district_population: int | None,
    hourly_times: list[str] | None,
    hourly_precip: list[float] | None,
    reference_rainfall_mm: float | None = None,
) -> ForecastBlock:
    """Rainfall-driven exposure trajectory (exposure-v1).

    growth(h) = 1 + min(1, cumulative_rain(h) / R_ref), R_ref = MET Malaysia heavy-rain
    threshold (RAINFALL_HEAVY_MM_24H, default 60 mm). exposed(h) = min(district
    population, exposed_now × growth(h)). Horizons not covered by the forecast series
    are listed in ``unavailable_horizons``; no point is synthesised for them.
    """
    r_ref = float(reference_rainfall_mm or setting("RAINFALL_HEAVY_MM_24H"))
    horizons = list(FORECAST_HORIZONS_HOURS)
    hazard_key = (hazard or "").strip().lower()
    if hazard_key not in RAINFALL_DRIVEN_HAZARDS:
        return ForecastBlock(
            status="unavailable",
            requested_horizons=horizons,
            unavailable_horizons=horizons,
            note=f"No forecast driver is available for hazard type '{hazard}'.",
        )
    if exposed_now is None:
        return ForecastBlock(
            status="insufficient_evidence",
            driver="Open-Meteo hourly precipitation",
            requested_horizons=horizons,
            unavailable_horizons=horizons,
            reference_rainfall_mm=r_ref,
            note="Baseline exposed population is unavailable, so no trajectory can be computed.",
        )
    if not hourly_precip:
        return ForecastBlock(
            status="unavailable",
            driver="Open-Meteo hourly precipitation",
            requested_horizons=horizons,
            unavailable_horizons=horizons,
            reference_rainfall_mm=r_ref,
            note="Weather forecast could not be retrieved.",
        )
    points: list[ForecastPoint] = []
    missing: list[int] = []
    cap = district_population if district_population and district_population > 0 else None
    for h in horizons:
        cum = cumulative_precip_at(hourly_precip, h)
        if cum is None:
            missing.append(h)
            continue
        growth = 1.0 + min(1.0, cum / r_ref) if r_ref > 0 else 1.0
        value = round(exposed_now * growth)
        if cap is not None:
            value = min(cap, value)
        valid_time = None
        if hourly_times:
            idx = min(h, len(hourly_times) - 1)
            valid_time = hourly_times[idx]
        points.append(
            ForecastPoint(
                hour_offset=h,
                valid_time=valid_time,
                cumulative_precip_mm=cum,
                estimated_exposed_population=int(value),
                growth_factor=round(growth, 3),
            )
        )
    covered = [p.hour_offset for p in points]
    return ForecastBlock(
        status="ok" if len(points) >= 2 else "insufficient_evidence",
        driver="Open-Meteo hourly precipitation (cumulative from assessment time)",
        horizon_hours=max(covered) if covered else None,
        requested_horizons=horizons,
        unavailable_horizons=missing,
        points=points,
        reference_rainfall_mm=r_ref,
        note=(
            "Modelled first-order exposure trajectory, not an observed or hydrological "
            "flood forecast."
        ),
    )


def build_hazard_forecast(
    *,
    hazard: str | None,
    exposed_now: int | None,
    district_population: int | None,
    steps: list[Any],
    driver: str | None,
    unavailable_reason: str | None,
    family: str | None = None,
    hourly_times: list[str] | None = None,
) -> ForecastBlock:
    """Exposure trajectory from hazard-specific growth steps (exposure-v2).

    ``steps`` come from :func:`hazard_evidence.trajectory`: each has an hour
    offset, a growth factor relative to now and the reading behind it.
    exposed(h) = min(district population, exposed_now × growth(h)).
    """
    from app.services.intelligence.hazard_evidence import RAIN_FAMILIES, TRAJECTORY_MODEL_VERSION

    horizons = list(FORECAST_HORIZONS_HOURS)
    r_ref = float(setting("RAINFALL_HEAVY_MM_24H"))
    if not steps:
        return ForecastBlock(
            status="unavailable", model=TRAJECTORY_MODEL_VERSION, driver=driver,
            requested_horizons=horizons, unavailable_horizons=horizons, hazard_family=family,
            note=unavailable_reason or f"No forecast driver is available for hazard type '{hazard}'.",
        )
    if exposed_now is None:
        return ForecastBlock(
            status="insufficient_evidence", model=TRAJECTORY_MODEL_VERSION, driver=driver,
            requested_horizons=horizons, unavailable_horizons=horizons, hazard_family=family,
            note="Baseline exposed population is unavailable, so no trajectory can be computed.",
        )
    cap = district_population if district_population and district_population > 0 else None
    points: list[ForecastPoint] = []
    for st in steps:
        value = round(exposed_now * st.growth)
        if cap is not None:
            value = min(cap, value)
        valid_time = hourly_times[min(st.hour_offset, len(hourly_times) - 1)] if hourly_times else None
        points.append(ForecastPoint(
            hour_offset=st.hour_offset, valid_time=valid_time,
            cumulative_precip_mm=st.cumulative_precip_mm,
            estimated_exposed_population=int(value), growth_factor=st.growth,
            driver_note=st.note, driver_value=st.driver_value,
        ))
    covered = [p.hour_offset for p in points]
    return ForecastBlock(
        status="ok" if len(points) >= 2 else "insufficient_evidence",
        model=TRAJECTORY_MODEL_VERSION,
        driver=driver,
        horizon_hours=max(covered),
        requested_horizons=horizons,
        unavailable_horizons=[h for h in horizons if h not in covered],
        points=points,
        reference_rainfall_mm=r_ref if family in RAIN_FAMILIES else None,
        hazard_family=family,
        note="Modelled first-order exposure trajectory driven by the hazard's own forecast data; not an observed count.",
    )


# ---------------------------------------------------------------------------
# Weather description used as a scoring input (only when the officer did not
# report one). Thresholds: MET Malaysia heavy rain (60 mm/24 h) via settings.
# ---------------------------------------------------------------------------
def weather_condition_from_forecast(precip_24h_mm: float | None) -> str | None:
    if precip_24h_mm is None:
        return None
    if precip_24h_mm >= setting("RAINFALL_HEAVY_MM_24H"):
        return f"Heavy rain forecast ({precip_24h_mm:.0f} mm / 24 h)"
    if precip_24h_mm >= 5.0:
        return f"Rain forecast ({precip_24h_mm:.0f} mm / 24 h)"
    return f"Clear / light rain forecast ({precip_24h_mm:.0f} mm / 24 h)"


def build_scoring_inputs(
    incident: dict[str, Any],
    *,
    exposed_estimate: int | None,
    forecast_weather: str | None,
) -> tuple[dict[str, Any], dict[str, str], list[str]]:
    """Assemble risk-graph inputs from usable facts and computed evidence.

    Returns (inputs, sources, assumptions). Inputs that are unknown are omitted
    so the risk graph's ``gather_inputs`` substitutes its documented default and
    lowers the confidence score accordingly.
    """
    inputs: dict[str, Any] = {}
    sources: dict[str, str] = {}
    assumptions: list[str] = []

    for field in ("severity", "casualties_count", "infrastructure_damage", "accessibility_score"):
        value = usable_fact(incident, field)
        if value is not None:
            inputs[field] = value
            sources[field] = "reported"

    reported_pop = usable_fact(incident, "affected_population")
    if isinstance(reported_pop, (int, float)) and reported_pop > 0:
        inputs["affected_population"] = int(reported_pop)
        sources["affected_population"] = "reported"
    elif exposed_estimate is not None:
        inputs["affected_population"] = int(exposed_estimate)
        sources["affected_population"] = "calculated"
        assumptions.append(
            f"Priority score uses the estimated {int(exposed_estimate):,} people exposed, "
            "because no affected count was reported."
        )

    # Urgency = the officially declared response tier (NADMA Directive 20 level).
    # Without it the risk graph would substitute a default "Medium" for 20 % of the score.
    level = str(incident.get("disaster_level") or "")
    urgency = {"Level 3": "Critical", "Level 2": "High", "Level 1": "Medium"}.get(level[:7])
    if urgency:
        inputs["urgency"] = urgency
        sources["urgency"] = "reported"
        assumptions.append(f"Urgency '{urgency}' comes from the declared {level}.")

    weather = usable_fact(incident, "weather_condition")
    if isinstance(weather, str) and weather.strip():
        inputs["weather_condition"] = weather.strip()
        sources["weather_condition"] = "reported"
    elif forecast_weather:
        inputs["weather_condition"] = forecast_weather
        sources["weather_condition"] = "observed"

    inputs["hazard"] = incident.get("type")
    return inputs, sources, assumptions


# ---------------------------------------------------------------------------
# Access constraints (rule-based; LLM only explains them)
# ---------------------------------------------------------------------------
LOW_ACCESSIBILITY_THRESHOLD = 40


def build_access_block(
    incident: dict[str, Any],
    *,
    routes: list[dict[str, Any]],
    precip_24h_mm: float | None,
) -> AccessBlock:
    """Derive access constraints from reported facts, routing and forecast.

    ``routes``: one entry per team checked: {team_id, routable, distance_km, duration_min}.
    """
    constraints: list[AccessConstraint] = []
    access = usable_fact(incident, "accessibility_score")
    access_i = int(access) if isinstance(access, (int, float)) else None
    if access_i is not None and access_i < LOW_ACCESSIBILITY_THRESHOLD:
        constraints.append(
            AccessConstraint(
                code="LOW_REPORTED_ACCESSIBILITY",
                severity="severe" if access_i < 20 else "moderate",
                description="Officer-reported accessibility is low.",
                source="reported",
                evidence=f"accessibility_score={access_i}/100 (threshold {LOW_ACCESSIBILITY_THRESHOLD})",
            )
        )
    damage = usable_fact(incident, "infrastructure_damage")
    if damage in ("Severe", "Moderate"):
        constraints.append(
            AccessConstraint(
                code="INFRASTRUCTURE_DAMAGE",
                severity="severe" if damage == "Severe" else "moderate",
                description=f"{damage} infrastructure damage reported.",
                source="reported",
                evidence=f"infrastructure_damage={damage}",
            )
        )
    routable = [r for r in routes if r.get("routable")]
    if routes and not routable:
        constraints.append(
            AccessConstraint(
                code="NO_ROAD_ROUTE",
                severity="severe",
                description="No drivable road route found from any checked rescue team.",
                source="calculated",
                evidence=f"OSRM routing: 0 of {len(routes)} team routes resolved",
            )
        )
    if precip_24h_mm is not None and precip_24h_mm >= setting("RAINFALL_HEAVY_MM_24H"):
        constraints.append(
            AccessConstraint(
                code="HEAVY_RAIN_FORECAST",
                severity="moderate",
                description="Forecast heavy rainfall may degrade road access.",
                source="observed",
                evidence=(
                    f"Open-Meteo 24 h precipitation {precip_24h_mm:.0f} mm ≥ "
                    f"{setting("RAINFALL_HEAVY_MM_24H"):.0f} mm"
                ),
            )
        )
    nearest = min(routable, key=lambda r: r.get("distance_km") or 1e9) if routable else None
    has_evidence = access_i is not None or damage is not None or bool(routes) or precip_24h_mm is not None
    return AccessBlock(
        status="ok" if has_evidence else "insufficient_evidence",
        reported_accessibility_score=access_i,
        reported_infrastructure_damage=damage if isinstance(damage, str) else None,
        teams_route_checked=len(routes),
        teams_routable=len(routable),
        nearest_road_distance_km=round(nearest["distance_km"], 2) if nearest and nearest.get("distance_km") is not None else None,
        nearest_road_duration_min=round(nearest["duration_min"], 1) if nearest and nearest.get("duration_min") is not None else None,
        constraints=constraints,
    )


# ---------------------------------------------------------------------------
# Staffing rule (staffing-v1) and multi-team suggestion
# ---------------------------------------------------------------------------
BASE_PERSONNEL_BY_SEVERITY: dict[str, int] = {
    "critical": 20,
    "high": 12,
    "medium": 8,
    "low": 4,
}
PERSONNEL_PER_REPORTED_CASUALTY = 0.5
PERSONNEL_PER_1000_EXPOSED = 1.0
MAX_EXPOSURE_PERSONNEL = 30


def required_personnel(
    severity: str | None, reported_casualties: int | None, exposed: int | None
) -> tuple[int, str]:
    """Planning headcount = base(severity) + ⌈0.5 × casualties⌉ + min(30, ⌈exposed/1000⌉)."""
    base = BASE_PERSONNEL_BY_SEVERITY.get((severity or "").strip().lower(), 8)
    cas = math.ceil(PERSONNEL_PER_REPORTED_CASUALTY * reported_casualties) if reported_casualties else 0
    exp = min(MAX_EXPOSURE_PERSONNEL, math.ceil(PERSONNEL_PER_1000_EXPOSED * exposed / 1000)) if exposed else 0
    total = max(1, base + cas + exp)
    parts = [f"{base} for {severity or 'unknown (treated as Medium)'} severity"]
    if cas:
        parts.append(f"{cas} for {reported_casualties} reported casualties")
    if exp:
        parts.append(f"{exp} for about {exposed:,} people exposed")
    basis = f"Suggested responders: {total} ({' + '.join(parts)})."
    return total, basis


def suggest_teams(
    ranked: list[dict[str, Any]],
    teams_by_id: dict[str, dict[str, Any]],
    need: int,
    max_teams: int = 4,
) -> tuple[list[SuggestedTeam], int]:
    """Greedily take best-ranked teams until the personnel need is covered.

    ``ranked``: agent ranking (best first) with team_id, score, distance_km.
    Each team contributes min(remaining need, its available personnel).
    Returns (suggestions, covered_personnel). Ordering is preserved (stable).
    """
    remaining = max(0, need)
    out: list[SuggestedTeam] = []
    for item in ranked:
        if remaining <= 0 or len(out) >= max_teams:
            break
        team = teams_by_id.get(str(item.get("team_id")))
        if not team:
            continue
        available = int(team.get("available_personnel") or 0)
        if available <= 0:
            continue
        take = min(remaining, available)
        remaining -= take
        out.append(
            SuggestedTeam(
                team_id=str(item.get("team_id")),
                display_id=team.get("display_id"),
                name=team.get("name"),
                agency=team.get("agency"),
                specialization=team.get("specialization"),
                recommended_personnel=take,
                available_personnel=available,
                road_distance_km=round(float(item["distance_km"]), 2) if item.get("distance_km") is not None else None,
                rank_score=round(float(item.get("score") or 0.0), 4),
                rationale=(
                    f"Rank {len(out) + 1} by the rescue agent's deterministic score "
                    f"(distance, capability, capacity); {available} personnel available, "
                    f"{take} recommended."
                ),
            )
        )
    covered = sum(s.recommended_personnel for s in out)
    return out, covered


__all__ = [
    "FACT_FIELDS",
    "fact_state",
    "usable_fact",
    "impact_radius_km",
    "estimate_exposed_population",
    "build_population_block",
    "build_forecast_block",
    "build_hazard_forecast",
    "cumulative_precip_at",
    "weather_condition_from_forecast",
    "build_scoring_inputs",
    "build_access_block",
    "required_personnel",
    "suggest_teams",
]
