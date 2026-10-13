"""Emerging-hazard prediction scan → ``hazard_predictions`` (not incidents).

Re-uses the deterministic Stage-A detector in
``agent/nodes/incident/predict_emerging.py`` (GDACS alert level, proximity,
district exposure from administrative_areas, Open-Meteo rainfall) and the LLM
only for the advisory text. Differences from the old ``run_prediction_scan``:

* Predictions are stored in their own versioned table, never as factual
  incidents. An officer may promote one to an incident (human action).
* Every candidate above the threshold is kept (not only the best one).
* A new version is written only when the assessment materially changes
  (score/confidence/exposure/window); otherwise the current row is kept, so
  scheduled scans do not create duplicates.
* Missing weather is recorded as *unavailable*, not as 0 mm.
"""

from __future__ import annotations

import threading
from datetime import UTC, datetime
from typing import Any

from agent.config.settings import agent_settings
from app.core.logger import logger
from app.services.base import require_supabase

TABLE = "hazard_predictions"
_scan_lock = threading.Lock()


def _material_change(prev: dict[str, Any], new: dict[str, Any]) -> bool:
    for key, tol in (("hazard_score", 2), ("confidence", 5), ("projected_within_hours", 3)):
        a, b = prev.get(key), new.get(key)
        if (a is None) != (b is None):
            return True
        if a is not None and abs(float(a) - float(b)) > tol:
            return True
    return prev.get("exposed_population") != new.get("exposed_population")


def compute_candidates() -> list[dict[str, Any]]:
    """Run Stage A for every active alert; return candidates ≥ threshold."""
    from agent.nodes.incident.predict_emerging import (
        _coord,
        _hours_until,
        compute_hazard_score,
    )
    from app.services import administrative_area_service as aas
    from app.services.intelligence import hazard_evidence as hz

    radius_km = float(agent_settings.PREDICTION_RADIUS_KM)
    window_hours = int(agent_settings.PREDICTION_WINDOW_HOURS)
    threshold = int(agent_settings.PREDICTION_SCORE_THRESHOLD)
    try:
        from agent.tools.disaster import get_active_alerts

        alerts = get_active_alerts() or []
    except Exception as exc:  # noqa: BLE001
        logger.warning("prediction scan: alert feed unavailable: %s", exc)
        return []

    out: list[dict[str, Any]] = []
    for alert in alerts:
        if not isinstance(alert, dict):
            continue
        lat, lng = _coord(alert.get("lat")), _coord(alert.get("lng"))
        if lat is None or lng is None:
            continue
        area, method = aas.resolve_area_strict(lat, lng, max_nearest_km=radius_km)
        if area is None:
            continue
        clat, clng = _coord(area.get("centroid_lat")), _coord(area.get("centroid_lng"))
        distance = aas._haversine_km(lat, lng, clat, clng) if clat is not None and clng is not None else 0.0
        if distance > radius_km:
            continue
        hours_ahead = _hours_until(alert.get("date"))
        if hours_ahead is not None and hours_ahead > float(window_hours):
            continue
        family = hz.hazard_family(alert.get("hazardType"))
        corr = hz.prediction_corroboration(family, lat, lng, window_hours)
        gdacs_affected = alert.get("affectedPopulation")
        score, confidence = compute_hazard_score(
            alert_level=alert.get("alertLevel"),
            distance_km=distance,
            radius_km=radius_km,
            population=area.get("population"),
            rain_24h_mm=0.0,
            gdacs_affected=gdacs_affected if isinstance(gdacs_affected, int) else None,
            weather_factor=corr["factor"],
            weather_applicable=corr["applicable"],
        )
        if score < threshold:
            continue
        uncertainty = list(corr["uncertainty"])
        if method != "polygon":
            uncertainty.append(f"District resolved by {method}.")
        event_id = alert.get("id") or alert.get("eventId") or f"{lat:.3f},{lng:.3f}"
        out.append(
            {
                "prediction_key": f"gdacs:{event_id}:{area.get('district_code') or area.get('id')}",
                "hazard_type": alert.get("hazardType"),
                "state": area.get("state"),
                "district": area.get("district"),
                "administrative_area_id": area.get("id"),
                "lat": lat,
                "lng": lng,
                "hazard_score": score,
                "confidence": confidence,
                "projected_within_hours": None if hours_ahead is None else round(hours_ahead, 1),
                "exposed_population": area.get("population"),
                "signals": {
                    "alert_level": alert.get("alertLevel"),
                    "distance_km": round(distance, 2),
                    "hazard_family": family,
                    **corr["signals"],
                    "corroboration": corr["label"],
                    "corroboration_factor": None if corr["factor"] is None else round(corr["factor"], 2),
                    "gdacs_affected_population": gdacs_affected,
                    "threshold": threshold,
                    "radius_km": radius_km,
                    "resolution": method,
                    "model": "predict_emerging.compute_hazard_score (weights .40/.25/.20/.15; "
                             + ("hazard-specific corroboration)" if corr["applicable"] else "no weather signal applies → .40/.25/.20 rescaled)"),
                },
                "evidence": [
                    {"key": "gdacs", "source": "GDACS RSS", "status": "available", "detail": str(event_id)},
                    {"key": "administrative_area", "source": "administrative_areas", "status": "available"},
                    *corr["evidence"],
                ],
                "uncertainty": uncertainty,
            }
        )
    return out


# ---------------------------------------------------------------------------
# Haze (transboundary smoke) — GDACS does not cover it, so it is detected from
# the CAMS PM2.5 forecast (Open-Meteo air-quality API) at every district centroid.
# ---------------------------------------------------------------------------
HAZE_PM25_THRESHOLD = 35.5  # µg/m³ 24-h mean → AQI 101 "Unhealthy for sensitive groups"


def haze_signal(times: list[str], pm25: list[float | None], now_local: datetime) -> dict[str, Any] | None:
    """Reduce an hourly PM2.5 series to the haze early-warning signal.

    Uses the trailing 24-h mean ending at each hour from now on. Returns None when
    the series has no usable values. ``hours_until_exceed`` is None when the
    threshold is not reached inside the forecast.
    """
    from agent.tools.weather.air_quality import pm25_to_aqi

    now_key = now_local.strftime("%Y-%m-%dT%H:00")
    start = next((i for i, t in enumerate(times) if t >= now_key), None)
    if start is None:
        return None
    vals = [None if v is None else float(v) for v in pm25]
    means: list[tuple[int, float]] = []
    for h in range(start, len(vals)):
        window = [v for v in vals[max(0, h - 23):h + 1] if v is not None]
        if len(window) >= 12:  # at least half a day of data in the window
            means.append((h, sum(window) / len(window)))
    if not means:
        return None
    peak_h, peak = max(means, key=lambda x: x[1])
    first = next((h for h, m in means if m >= HAZE_PM25_THRESHOLD), None)
    future = [v for v in vals[start:] if v is not None]
    exceed_share = sum(1 for v in future if v >= HAZE_PM25_THRESHOLD) / len(future) if future else 0.0
    return {
        "peak_pm25_24h": round(peak, 1),
        "peak_aqi": pm25_to_aqi(peak),
        "peak_at": times[peak_h],
        "hours_until_exceed": None if first is None else first - start,
        "exceed_hour_share": round(exceed_share, 2),
    }


def haze_score(aqi: int) -> int:
    """AQI → 0–100 hazard score: AQI 101 → 55 (alert threshold), 151 → 70, 201 → 85, ≥ 251 → 100."""
    if aqi < 101:
        return round(aqi * 54 / 100)
    return min(100, round(55 + (aqi - 101) * 0.3))


def compute_haze_candidates(now_local: datetime | None = None) -> list[dict[str, Any]]:
    """One candidate per state whose districts are forecast to reach unhealthy PM2.5."""
    return _haze_scan(now_local)[0]


def _haze_scan(now_local: datetime | None = None) -> tuple[list[dict[str, Any]], bool]:
    """(candidates, forecast_available)."""
    from datetime import timedelta, timezone

    from agent.tools.weather.air_quality import aqi_category, get_pm25_forecasts
    from app.services import administrative_area_service as aas

    now_local = now_local or datetime.now(timezone(timedelta(hours=8)))
    areas = [
        a for a in aas._cached_areas()
        if a.get("centroid_lat") is not None and a.get("centroid_lng") is not None
    ]
    if not areas:
        return [], False
    series = get_pm25_forecasts([(float(a["centroid_lat"]), float(a["centroid_lng"])) for a in areas])
    if series is None:
        logger.warning("haze scan: air-quality forecast unavailable; no haze predictions this run")
        return [], False

    by_state: dict[str, list[tuple[dict[str, Any], dict[str, Any]]]] = {}
    for area, s in zip(areas, series):
        if not s:
            continue
        sig = haze_signal(s["times"], s["pm2_5"], now_local)
        if sig and sig["hours_until_exceed"] is not None:
            by_state.setdefault(str(area.get("state")), []).append((area, sig))

    out: list[dict[str, Any]] = []
    for state, hits in by_state.items():
        hits.sort(key=lambda x: -x[1]["peak_pm25_24h"])
        worst_area, worst = hits[0]
        exposed = [int(a.get("population")) for a, _ in hits if isinstance(a.get("population"), int)]
        score = haze_score(worst["peak_aqi"])
        confidence = min(90, round(40 + 50 * worst["exceed_hour_share"]))
        out.append(
            {
                "prediction_key": f"haze:{state}",
                "hazard_type": "Haze",
                "state": state,
                "district": worst_area.get("district"),
                "administrative_area_id": worst_area.get("id"),
                "lat": float(worst_area["centroid_lat"]),
                "lng": float(worst_area["centroid_lng"]),
                "hazard_score": score,
                "confidence": confidence,
                "projected_within_hours": float(worst["hours_until_exceed"]),
                "exposed_population": sum(exposed) if exposed else None,
                "signals": {
                    "peak_pm25_24h_ugm3": worst["peak_pm25_24h"],
                    "peak_aqi": worst["peak_aqi"],
                    "aqi_category": aqi_category(worst["peak_aqi"]),
                    "peak_at": worst["peak_at"],
                    "districts_affected": [a.get("district") for a, _ in hits],
                    "threshold_pm25_ugm3": HAZE_PM25_THRESHOLD,
                    "model": "CAMS PM2.5 forecast, trailing 24-h mean → US EPA AQI",
                },
                "evidence": [
                    {"key": "air_quality", "source": "Open-Meteo air-quality API (CAMS)", "status": "available",
                     "detail": f"{len(hits)} district(s) ≥ {HAZE_PM25_THRESHOLD} µg/m³ 24-h mean; peak {worst['peak_pm25_24h']} µg/m³ at {worst['peak_at']}"},
                    {"key": "administrative_area", "source": "administrative_areas", "status": "available"},
                ],
                "uncertainty": [
                    "Forecast PM2.5 from the CAMS model, not station readings — confirm with DOE APIMS before acting.",
                    *(["Population is unknown for some affected districts."] if len(exposed) < len(hits) else []),
                ],
            }
        )
    return out, True


def run_scan(*, with_advisory: bool = True) -> dict[str, Any]:
    """Compute candidates and upsert versioned predictions. Never raises."""
    if not _scan_lock.acquire(blocking=False):
        return {"status": "skipped", "reason": "A scan is already running."}
    try:
        supabase = require_supabase()
        haze, haze_available = _haze_scan()
        candidates = compute_candidates() + haze
        written = unchanged = expired = 0
        if haze_available:
            # Haze that is no longer forecast is expired (kept for audit), not left active.
            live = {c["prediction_key"] for c in haze}
            stale = (
                supabase.table(TABLE).select("id, prediction_key").eq("is_current", True).eq("status", "active")
                .like("prediction_key", "haze:%").execute()
            ).data or []
            for row in stale:
                if row["prediction_key"] not in live:
                    supabase.table(TABLE).update({"status": "expired"}).eq("id", row["id"]).execute()
                    expired += 1
        for cand in candidates:
            cur = (
                supabase.table(TABLE).select("*").eq("prediction_key", cand["prediction_key"])
                .eq("is_current", True).limit(1).execute()
            ).data or []
            prev = cur[0] if cur else None
            if prev and not _material_change(prev, cand):
                unchanged += 1
                continue
            advisory, adv_src = None, None
            if with_advisory:
                from agent.nodes.incident.predict_emerging import advisory_with_source

                signals = {**cand["signals"], "hazard_type": cand["hazard_type"], "district": cand["district"],
                           "state": cand["state"], "population": cand["exposed_population"],
                           "projected_within_hours": cand["projected_within_hours"]}
                advisory, adv_src = advisory_with_source(signals)
            row = {**cand, "advisory": advisory, "advisory_source": adv_src,
                   "version": (int(prev["version"]) + 1) if prev else 1,
                   "is_current": True, "status": "active",
                   "generated_at": datetime.now(UTC).isoformat()}
            if prev:
                supabase.table(TABLE).update({"is_current": False}).eq("id", prev["id"]).execute()
            try:
                supabase.table(TABLE).insert(row).execute()
                written += 1
            except Exception as exc:  # noqa: BLE001 — keep previous current on failure
                logger.warning("prediction insert failed for %s: %s", cand["prediction_key"], exc)
                if prev:
                    supabase.table(TABLE).update({"is_current": True}).eq("id", prev["id"]).execute()
        return {"status": "ok", "candidates": len(candidates), "written": written, "unchanged": unchanged,
                "expired": expired, "haze_forecast_available": haze_available,
                "scanned_at": datetime.now(UTC).isoformat()}
    except Exception as exc:  # noqa: BLE001
        logger.error("prediction scan failed: %s", exc)
        return {"status": "failed", "reason": "Prediction scan failed; see server logs."}
    finally:
        _scan_lock.release()


def list_current(limit: int = 50) -> list[dict[str, Any]]:
    supabase = require_supabase()
    return list(
        (
            supabase.table(TABLE).select("*").eq("is_current", True).eq("status", "active")
            .order("hazard_score", desc=True).order("generated_at", desc=True).limit(limit).execute()
        ).data or []
    )


__all__ = ["run_scan", "list_current", "compute_candidates", "compute_haze_candidates"]
