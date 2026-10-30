"""Canonical incident analysis pipeline (single authoritative orchestration).

Entry points
============
* :func:`request_assessment` — validate + create (or reuse) a run record.
  Called by ``POST /incidents`` (trigger ``incident_created``), by
  ``PATCH /incidents/{id}`` when facts change (``incident_updated``) and by
  ``POST /incidents/{id}/assessment`` (``manual_reassess``).
* :func:`run_assessment` — executes one claimed run (FastAPI background task).

Stages (each recorded in ``stage_status``)
==========================================
A. Evidence retrieval — persisted incident, canonical administrative area
   (DOSM population + PLANMalaysia boundary), hazard-specific observations
   (hazard_evidence: rain/river for floods, PM2.5 for haze, gusts for storms,
   fire weather for fires), shelters, relevant stock, deployable teams with
   authoritative capacity, OSRM road routes.
B. Deterministic calculation — exposure estimate, hazard-driven trajectory,
   risk-graph priority/confidence (agent/nodes/risk), access constraints,
   staffing need, rescue ranking (agent/agents/rescue_agent) and team cover.
C. LLM reasoning — impact interpretation + advisory decision (numbers in, words out).
D. Validation + persistence — typed blocks, unsupported-number flags,
   provenance, model versions; ``incidents.ai_priority_score`` mirrors the run.

Guarantees: factual incident columns are never modified; nothing is
dispatched, allocated or published; a failure leaves the incident intact and
the run marked ``failed`` with a user-safe message.
"""

from __future__ import annotations

from math import asin, cos, radians, sin, sqrt
from typing import Any

from agent.config.settings import agent_settings
from app.core.cache import clear_cache
from app.core.logger import logger
from app.services.base import get_myr_now_iso, require_supabase
from app.services.intelligence import deterministic as det
from app.services.intelligence import repository as repo
from app.services.intelligence.contract import (
    EXPOSURE_MODEL_VERSION,
    PIPELINE_VERSION,
    REASONING_PROMPT_VERSION,
    STAFFING_RULE_VERSION,
    EvidenceItem,
    IncidentAssessment,
    PriorityFactor,
    RescueBlock,
    ScoringBlock,
)

ROUTE_CHECK_TEAMS = 3
FORECAST_WINDOW_HOURS = 72


def _now_iso() -> str:
    return get_myr_now_iso()


def _haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    d_lat = radians(lat2 - lat1)
    d_lng = radians(lng2 - lng1)
    a = sin(d_lat / 2) ** 2 + cos(radians(lat1)) * cos(radians(lat2)) * sin(d_lng / 2) ** 2
    return 2 * 6371.0088 * asin(sqrt(min(1.0, a)))


def load_incident(supabase: Any, incident_id: str) -> dict[str, Any] | None:
    from app.services.incident.incident_service import _find_incident_row

    row = _find_incident_row(supabase, incident_id)
    if not row:
        return None
    inc = dict(row)
    dt = inc.pop("disaster_types", None)
    if not inc.get("type") and isinstance(dt, dict):
        inc["type"] = dt.get("name")
    for k in ("lat", "lng"):
        if inc.get(k) is not None:
            inc[k] = float(inc[k])
    return inc


def request_assessment(
    incident_id: str,
    *,
    trigger: str,
    requested_by: str | None = None,
    idempotency_key: str | None = None,
) -> tuple[IncidentAssessment, bool]:
    """Create a queued run (or return the in-flight/idempotent one).

    Returns (assessment, created). Only when ``created`` is True should the
    caller schedule :func:`run_assessment`.
    """
    supabase = require_supabase()
    incident = load_incident(supabase, incident_id)
    if incident is None:
        from fastapi import HTTPException

        raise HTTPException(status_code=404, detail=f"Incident {incident_id} not found")
    if incident.get("status") in ("Rejected", "Archived"):
        from fastapi import HTTPException

        raise HTTPException(status_code=409, detail="Rejected or archived incidents are not analysed.")
    row, created = repo.create_run(
        supabase,
        incident=incident,
        trigger=trigger,
        requested_by=requested_by,
        idempotency_key=idempotency_key,
    )
    model = repo.to_model(row)
    assert model is not None
    return model, created


def safe_request_assessment(incident_id: str, **kwargs: Any) -> IncidentAssessment | None:
    """Like :func:`request_assessment` but never raises (used after incident save)."""
    try:
        model, created = request_assessment(incident_id, **kwargs)
        return model if created else None
    except Exception as exc:  # noqa: BLE001 — the incident is already saved
        logger.warning("Could not queue analysis for incident %s: %s", incident_id, exc)
        return None


def _resolve_area(incident: dict[str, Any]) -> tuple[dict[str, Any] | None, str, float | None]:
    from app.services.geo import administrative_area_service as aas

    area = None
    method = "unresolved"
    if incident.get("administrative_area_id"):
        for a in aas._cached_areas():
            if str(a.get("id")) == str(incident["administrative_area_id"]):
                area, method = dict(a), "incident_reference"
                break
    if area is None and incident.get("lat") is not None and incident.get("lng") is not None:
        area, method = aas.resolve_area_strict(float(incident["lat"]), float(incident["lng"]))
    if area is None:
        found = aas.find_area(incident.get("state"), incident.get("district"))
        if found:
            area, method = found, "reported_district_name"
    return area, method, (aas.area_km2(area) if area else None)


def _route_checks(incident: dict[str, Any], teams: list[dict[str, Any]]) -> list[dict[str, Any]]:
    from agent.tools.gis.routing import get_route

    lat, lng = incident.get("lat"), incident.get("lng")
    if lat is None or lng is None:
        return []
    candidates = []
    for t in teams:
        try:
            d = _haversine_km(float(lat), float(lng), float(t["lat"]), float(t["lng"]))
        except (KeyError, TypeError, ValueError):
            continue
        candidates.append((d, t))
    candidates.sort(key=lambda x: (x[0], str(x[1].get("id"))))
    checks: list[dict[str, Any]] = []
    for _, team in candidates[:ROUTE_CHECK_TEAMS]:
        route = get_route((float(team["lat"]), float(team["lng"])), (float(lat), float(lng)))
        checks.append(
            {
                "team_id": str(team.get("id")),
                "routable": route is not None,
                "distance_km": route.distance_km if route else None,
                "duration_min": route.duration_min if route else None,
            }
        )
    return checks


# ---------------------------------------------------------------------------
# Execute one run
# ---------------------------------------------------------------------------
def run_assessment(assessment_id: str) -> IncidentAssessment | None:
    """Execute a claimed run end-to-end. Never raises (background-task safe)."""
    try:
        supabase = require_supabase()
    except Exception as exc:  # noqa: BLE001
        logger.error("assessment %s: database unavailable: %s", assessment_id, exc)
        return None
    claimed = repo.claim_run(supabase, assessment_id)
    if not claimed:
        logger.info("assessment %s already claimed or not queued; skipping", assessment_id)
        return None
    try:
        payload = _execute(supabase, claimed)
    except Exception as exc:  # noqa: BLE001 — facts stay intact; run marked failed
        logger.exception("assessment %s failed: %s", assessment_id, exc)
        payload = {
            "status": "failed",
            "error": "Analysis failed due to an internal error. The incident record is unchanged; you can retry.",
            "model_metadata": {"pipeline": PIPELINE_VERSION},
        }
    row = repo.finish_run(supabase, assessment_id, payload)
    if row and payload.get("status") in repo.USABLE_STATUSES and payload.get("priority_score") is not None:
        try:
            supabase.table("incidents").update(
                {"ai_priority_score": payload["priority_score"]}
            ).eq("id", claimed["incident_id"]).execute()
            clear_cache()
        except Exception as exc:  # noqa: BLE001
            logger.warning("assessment %s: could not mirror ai_priority_score: %s", assessment_id, exc)
    return repo.to_model(row)


def _execute(supabase: Any, run: dict[str, Any]) -> dict[str, Any]:
    from agent.agents.rescue_agent import run_rescue
    from agent.agents.risk_agent import run_risk_assessment
    from agent.tools import resources as resource_tools
    from app.services.intelligence import hazard_evidence as hz

    incident = load_incident(supabase, str(run["incident_id"]))
    if incident is None:
        return {"status": "failed", "error": "Incident no longer exists."}

    stage: dict[str, str] = {}
    evidence: list[EvidenceItem] = []
    assumptions: list[str] = []
    uncertainty: list[str] = []
    retrieved = _now_iso()

    evidence.append(
        EvidenceItem(
            key="incident",
            label="Incident record (officer-reported facts)",
            source="vanguard.incidents",
            status="available",
            retrieved_at=retrieved,
            detail=f"display_id={incident.get('display_id')}, status={incident.get('status')}",
        )
    )
    unknown_facts = [f for f in det.FACT_FIELDS if det.fact_state(incident, f) == "unknown"]
    disputed = [f for f in det.FACT_FIELDS if det.fact_state(incident, f) == "disputed"]
    if unknown_facts:
        uncertainty.append("Unknown incident facts: " + ", ".join(unknown_facts))
    if disputed:
        uncertainty.append("Disputed incident facts excluded from scoring: " + ", ".join(disputed))

    media_count = len(incident.get("media_urls") or [])
    if media_count:
        evidence.append(
            EvidenceItem(
                key="media",
                label="Attached photos/videos",
                source="incident_media storage",
                status="partial",
                detail=f"{media_count} attachment(s). Photos are screened by the AI credibility check (advisory); officer review required.",
            )
        )

    # --- A1 administrative area --------------------------------------------
    area, resolution, area_km2 = _resolve_area(incident)
    stage["administrative_area"] = "ok" if area else "insufficient_evidence"
    evidence.append(
        EvidenceItem(
            key="administrative_area",
            label="Canonical administrative area (DOSM population, PLANMalaysia boundary)",
            source="vanguard.administrative_areas",
            status="available" if area else "unavailable",
            retrieved_at=retrieved,
            coverage=f"{area.get('district')}, {area.get('state')}" if area else None,
            detail=f"resolution={resolution}; population_year={area.get('population_year')}" if area else f"resolution={resolution}",
        )
    )

    # --- A2 hazard-specific observations -----------------------------------
    # Each hazard is watched through its own data: rain + river discharge for
    # floods, PM2.5/AQI for haze, gusts for storms, humidity/heat for fires.
    family = hz.hazard_family(incident.get("type"))
    lat, lng = incident.get("lat"), incident.get("lng")
    hazard_in = hz.collect(
        family,
        float(lat) if lat is not None else None,
        float(lng) if lng is not None else None,
        FORECAST_WINDOW_HOURS,
    )
    # Heavy rain for this district: its own 2-year rain when the history is
    # available (climatology), else the national setting.
    from app.services.intelligence import climatology

    rain_ref, rain_basis = climatology.rain_reference(area)
    if family in hz.RAIN_FAMILIES:
        assumptions.append(
            f"Heavy rain here means {rain_ref:g} mm in 24 h: the {rain_basis}." if rain_basis
            else f"Heavy rain uses the national line ({rain_ref:g} mm in 24 h); no local climate history was available."
        )
    hazard_obs = hz.observations(family, hazard_in, rain_ref=rain_ref)

    # --- A3 report credibility (advisory: is this report likely real?) ------
    from app.services.intelligence.credibility import assess_credibility

    credibility = assess_credibility(supabase, incident, family, hazard_obs)
    stage["credibility"] = "ok" if credibility.get("status") == "ok" else "skipped"
    if credibility.get("verdict") == "Possibly false":
        # Flagged on facts alone, whoever reported or verified it.
        uncertainty.insert(0, "Possible false alarm: independent evidence does not support this report "
                              f"({credibility.get('suggestion')}). Confirm on scene before committing resources.")

    from app.services.intelligence.events import event_for_incident

    wider_event = event_for_incident(supabase, str(incident.get("id")))
    if wider_event and wider_event.get("under_declared"):
        uncertainty.append(
            f"Part of a wider {wider_event['hazard'].lower()} event: {wider_event['incident_count']} incidents in "
            f"{len(wider_event['states'])} state(s), combined priority {wider_event.get('combined_priority')}. "
            f"Declared {wider_event.get('declared_level') or 'level'} is below what its spread suggests "
            f"({wider_event['suggested_level']})."
        )
    hourly = hazard_in.precip
    precip_24h = det.cumulative_precip_at(hourly.precip_mm, 24) if hourly else None
    if "precip" in hazard_in.requested:
        evidence.append(
            EvidenceItem(
                key="weather_forecast",
                label="Hourly precipitation forecast",
                source="Open-Meteo forecast API",
                status="available" if hourly else "unavailable",
                retrieved_at=hourly.retrieved_at if hourly else retrieved,
                coverage=(
                    f"{len(hourly.precip_mm)} h from {hourly.times[0]} ({hourly.timezone}) at "
                    f"{hourly.latitude:.3f},{hourly.longitude:.3f}"
                ) if hourly else None,
            )
        )
    evidence.extend(hz.evidence_items(family, hazard_in, hazard_obs, retrieved))
    missing_sources = [e.label for e in evidence if e.status == "unavailable"]
    stage["weather"] = "ok" if not hazard_in.requested or any(
        e.status == "available" for e in evidence if e.key in hz.HAZARD_DATA_KEYS
    ) else "unavailable"
    if lat is None or lng is None:
        uncertainty.append("Incident has no coordinates; hazard observations were not retrieved.")
    elif missing_sources:
        uncertainty.append("Data not retrieved: " + ", ".join(missing_sources) + ".")
    if "precip" in hazard_in.requested and not hourly:
        uncertainty.append("Weather forecast unavailable; trajectory and weather factor not computed from forecast.")

    # --- A3 deployable teams (authoritative capacity) ------------------------
    # A failed read is "could not be read", never "no teams": the rest of the
    # assessment still runs and the rescue stage reports itself unavailable.
    teams_readable = True
    try:
        teams = resource_tools.get_deployable_teams()
    except Exception as exc:  # noqa: BLE001
        logger.warning("assessment: rescue teams unavailable: %s", exc)
        teams, teams_readable = list[dict[str, Any]](), False
        uncertainty.append("Rescue team capacity could not be read; no teams were suggested.")
    teams_by_id = {str(t.get("id")): t for t in teams}
    evidence.append(
        EvidenceItem(
            key="rescue_capacity",
            label="Deployable rescue teams and available personnel",
            source="vanguard.rescue_teams + mission_assignments (capacity_service)",
            status="available" if teams else "unavailable",
            retrieved_at=retrieved,
            detail=(f"{len(teams)} eligible team(s) with spare personnel" if teams_readable
                    else "Team data could not be read"),
        )
    )

    # --- B1 population + forecast -------------------------------------------
    population = det.build_population_block(incident, area, resolution, area_km2)
    stage["population"] = population.status
    if population.status != "ok":
        uncertainty.append(population.note or "Exposed population could not be estimated.")
    if population.impact_radius_km:
        sev = str(det.usable_fact(incident, "severity") or "unknown-severity").lower()
        assumptions.append(
            f"People exposed are estimated within {population.impact_radius_km:g} km of the incident for a "
            f"{sev} {str(incident.get('type') or 'hazard').lower()}, from the district's population density. "
            "This is a planning estimate, not a head count."
        )
    # Project from the confirmed figure when one was reported, so the predicted
    # path continues the officer-reported series instead of jumping to a
    # different (modelled) quantity.
    reported_now = det.usable_fact(incident, "affected_population")
    if isinstance(reported_now, (int, float)) and reported_now > 0:
        baseline, baseline_source = int(reported_now), "reported"
    else:
        baseline, baseline_source = population.estimated_exposed_population, "modelled"
    steps, driver, no_trend_reason = hz.trajectory(family, hazard_in, rain_ref=rain_ref)
    forecast = det.build_hazard_forecast(
        hazard=incident.get("type"),
        exposed_now=baseline,
        district_population=population.district_population,
        steps=steps,
        driver=driver,
        unavailable_reason=no_trend_reason,
        family=family,
        hourly_times=hourly.times if hourly and family in hz.RAIN_FAMILIES else None,
        rain_ref=rain_ref,
    )
    if baseline is not None:
        forecast.baseline_population = baseline
        forecast.baseline_source = baseline_source  # type: ignore[assignment]
    if forecast.status == "unavailable" and driver is None and family not in hz.NEEDS:
        stage["forecast"] = "skipped"
    else:
        stage["forecast"] = forecast.status
    if forecast.status == "ok":
        start = "the reported affected count" if baseline_source == "reported" else "the estimated exposed population"
        assumptions.append(f"{hz.trend_explanation(family, rain_ref) or 'Trend follows ' + str(driver) + '.'} It starts from {start}.")
    else:
        uncertainty.append(f"No exposure trend: {forecast.note}")

    # --- B2 scoring (risk graph, no DB writes: incident_id=None) -------------
    forecast_weather = hz.weather_condition_text(family, hazard_obs) or det.weather_condition_from_forecast(precip_24h, rain_ref)
    inputs, sources, input_assumptions = det.build_scoring_inputs(
        incident, exposed_estimate=population.estimated_exposed_population, forecast_weather=forecast_weather
    )
    assumptions.extend(input_assumptions)
    risk = run_risk_assessment(inputs, incident_id=None)
    # Map each factor to where its input came from; inputs the risk graph had to
    # default are marked "default" so the console never presents them as facts.
    factor_input = {"severity": "severity", "urgency": "urgency", "casualties": "casualties_count",
                    "population": "affected_population", "infrastructure": "infrastructure_damage",
                    "access": "accessibility_score", "weather": "weather_condition"}
    factors = [
        PriorityFactor.model_validate({**f, "source": sources.get(factor_input.get(f["key"], ""), "default")})
        for f in risk.factors
    ]
    scoring = ScoringBlock(
        priority_score=risk.priority_score,
        confidence_score=risk.confidence_score,
        inputs_used={k: v for k, v in inputs.items() if k != "hazard"},
        input_sources=sources,  # type: ignore[arg-type]
        substitutions=risk.substitutions,
        factors=factors,
    )
    stage["scoring"] = "ok"
    scoring.wider_event = wider_event

    # --- B3 access -----------------------------------------------------------
    routes = _route_checks(incident, teams)
    access = det.build_access_block(incident, routes=routes, precip_24h_mm=precip_24h, rain_ref=rain_ref)
    access.constraints.extend(hz.access_constraints(family, hazard_obs))
    stage["access"] = access.status
    if routes:
        evidence.append(
            EvidenceItem(
                key="road_routing",
                label="Road routes from nearest deployable teams",
                source="OSRM public routing API",
                status="available" if any(r["routable"] for r in routes) else "partial",
                retrieved_at=_now_iso(),
                detail=f"{sum(1 for r in routes if r['routable'])}/{len(routes)} routes resolved",
            )
        )

    # --- B4 rescue recommendation (advisory; no DB writes: no incident id) ---
    need, need_basis = det.required_personnel(
        det.usable_fact(incident, "severity"),
        population.reported_casualties,
        population.estimated_exposed_population,
    )
    assumptions.append(need_basis)
    rescue_block: RescueBlock
    if incident.get("lat") is None or incident.get("lng") is None:
        rescue_block = RescueBlock(status="insufficient_evidence", reason="Incident has no coordinates.")
    elif not teams_readable:
        rescue_block = RescueBlock(status="unavailable", required_personnel=need,
                                   required_personnel_basis=need_basis,
                                   reason="Rescue team data could not be read.")
    else:
        rescue = run_rescue(
            {
                "lat": incident["lat"],
                "lng": incident["lng"],
                "severity": det.usable_fact(incident, "severity"),
                "title": incident.get("title"),
                "district": incident.get("district"),
                "location": incident.get("location"),
                "type": incident.get("type"),
                "required_personnel": need,
            }
        )
        ranked = [
            {"team_id": str(r.team_id), "score": r.score, "distance_km": r.distance_km}
            for r in rescue.ranked_teams
        ]
        suggestions, covered = det.suggest_teams(ranked, teams_by_id, need)
        rescue_block = RescueBlock(
            status="ok" if suggestions else "insufficient_evidence",
            required_personnel=need,
            required_personnel_basis=need_basis,
            suggested_teams=suggestions,
            covered_personnel=covered,
            shortfall_personnel=max(0, need - covered),
            excluded=[{"team_id": str(e.team_id), "reason": e.reason} for e in rescue.excluded],
            mission_title=rescue.recommendation.action_text if rescue.recommendation else None,
            mission_objective=rescue.recommendation.rationale if rescue.recommendation else None,
            reason=rescue.error,
        )
    stage["rescue"] = rescue_block.status

    # --- C reasoning ---------------------------------------------------------
    from app.services.intelligence.reasoning import run_reasoning

    llm_evidence = {
        "hazard_type": incident.get("type"),
        "hazard_family": family,
        "hazard_observations": hazard_obs,
        "reported_severity": det.usable_fact(incident, "severity"),
        "incident_status": incident.get("status"),
        "occurred_at": str(incident.get("occurred_at")),
        "district": incident.get("district"),
        "state": incident.get("state"),
        "fact_states": {f: det.fact_state(incident, f) for f in det.FACT_FIELDS},
        "reported_facts": {f: det.usable_fact(incident, f) for f in det.FACT_FIELDS},
        "priority_score_0_100": scoring.priority_score,
        "input_completeness_confidence_0_100": scoring.confidence_score,
        "defaulted_scoring_inputs": scoring.substitutions,
        "population": population.model_dump(exclude_none=True),
        "forecast_points": [p.model_dump(exclude_none=True) for p in forecast.points],
        "forecast_status": forecast.status,
        "forecast_driver": forecast.driver,
        "forecast_note": forecast.note,
        "access": access.model_dump(exclude_none=True),
        "rescue": {
            "required_personnel": rescue_block.required_personnel,
            "covered_personnel": rescue_block.covered_personnel,
            "shortfall_personnel": rescue_block.shortfall_personnel,
            "suggested_teams": [
                {"name": s.name, "agency": s.agency, "personnel": s.recommended_personnel,
                 "road_distance_km": s.road_distance_km}
                for s in rescue_block.suggested_teams
            ],
        },
        "media_attachments": media_count,
        "evidence_check": {
            "verdict": credibility.get("verdict"),
            "supports": [s["detail"] for s in credibility.get("signals", []) if s.get("effect") == "supports"],
            "weakens": [s["detail"] for s in credibility.get("signals", []) if s.get("effect") == "weakens"],
        } if credibility.get("status") == "ok" else None,
        "wider_event": {
            k: wider_event.get(k) for k in (
                "hazard", "incident_count", "states", "districts", "affected_people", "combined_priority",
                "highest_single_priority", "declared_level", "suggested_level", "under_declared",
            )
        } if wider_event else None,
        "uncertainty": uncertainty,
    }
    analysis, decision, flags = run_reasoning(incident, llm_evidence)
    stage["reasoning"] = analysis.status

    # --- D status + persistence payload -------------------------------------
    degraded = [k for k, v in stage.items() if v not in ("ok", "skipped", "flagged")]
    if stage["population"] != "ok" and stage["access"] != "ok":
        status = "insufficient_evidence"
    elif degraded:
        status = "partial"
    else:
        status = "completed"

    return {
        "status": status,
        "priority_score": scoring.priority_score,
        "confidence_score": scoring.confidence_score,
        "estimated_affected_population": population.estimated_exposed_population,
        "forecast_horizon_hours": forecast.horizon_hours,
        "scoring": scoring.model_dump(),
        "population": population.model_dump(),
        "forecast": forecast.model_dump(),
        "access_constraints": access.model_dump(),
        "impact_analysis": analysis.model_dump(),
        "decision_recommendation": decision.model_dump(),
        "rescue_recommendation": rescue_block.model_dump(),
        "evidence": [e.model_dump() for e in evidence],
        "credibility": credibility,
        "assumptions": assumptions,
        "uncertainty": uncertainty,
        "validation_flags": flags,
        "stage_status": stage,
        "error": None,
        "model_metadata": {
            "pipeline": PIPELINE_VERSION,
            "exposure_model": EXPOSURE_MODEL_VERSION,
            "trajectory_model": hz.TRAJECTORY_MODEL_VERSION,
            "hazard_family": family,
            "staffing_rule": STAFFING_RULE_VERSION,
            "risk_model": "agent.nodes.risk (weighted linear, fixed weights)",
            "rescue_ranking": "agent.agents.rescue_agent (deterministic composite score)",
            "llm_model": analysis.model if analysis.status in ("ok", "flagged") else None,
            "llm_prompt": REASONING_PROMPT_VERSION,
            "llm_configured": bool(agent_settings.GEMINI_API_KEY or agent_settings.FALLBACK_LLM_API_KEY),
        },
    }


# Bulk: analyse every active incident that has no usable assessment yet
BULK_ASSESS_LIMIT = 50
_INACTIVE = ("Resolved", "Rejected", "Archived")


def request_pending_assessments(*, requested_by: str | None, include_stale: bool = False) -> dict[str, Any]:
    """Queue runs for active incidents without a usable assessment (optionally also stale ones).

    Returns {"queued": [assessment ids], "skipped": n, "limit": BULK_ASSESS_LIMIT}.
    Incidents already analysed, or with a run in flight, are skipped. The caller
    runs the queued ids sequentially (see :func:`run_assessments`), so a bulk
    request never fires dozens of parallel LLM calls into a rate-limited quota.
    """
    supabase = require_supabase()
    rows = supabase.table("incidents").select("id, status").execute().data or []
    active = [str(r["id"]) for r in rows if r.get("status") not in _INACTIVE]
    latest = repo.latest_usable_for_incidents(supabase, active)
    queued: list[str] = []
    skipped = 0
    for iid in active:
        row = latest.get(iid)
        usable = row is not None and row.get("status") in repo.USABLE_STATUSES
        model = repo.to_model(row) if usable else None
        stale = bool(model and model.is_stale)
        in_flight = row is not None and row.get("status") in ("queued", "processing")
        if in_flight or (usable and not (include_stale and stale)):
            skipped += 1
            continue
        if len(queued) >= BULK_ASSESS_LIMIT:
            skipped += 1
            continue
        model = safe_request_assessment(iid, trigger="manual_reassess", requested_by=requested_by)
        if model is not None:
            queued.append(model.id)
        else:
            skipped += 1
    return {"queued": queued, "skipped": skipped, "limit": BULK_ASSESS_LIMIT}


def run_assessments(assessment_ids: list[str]) -> None:
    """Run queued assessments one after another (background-task safe)."""
    for aid in assessment_ids:
        run_assessment(aid)


__all__ = [
    "request_assessment",
    "request_pending_assessments",
    "safe_request_assessment",
    "run_assessment",
    "run_assessments",
    "load_incident",
]
