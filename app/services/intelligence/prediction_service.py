"""Emerging-hazard prediction scan → ``hazard_predictions`` (not incidents).

Three detectors feed one table:

* **Forecast watch** (intelligence/forecast_watch.py) — flood, flash flood,
  landslide, storm, forest fire and drought from forecasts at every district.
* **Haze scan** — CAMS PM2.5 forecast at every district (below).
* **GDACS alerts** — published global alerts near Malaysia, scored with the
  hazard's own corroborating data (compute_candidates).

The LLM only writes the advisory text. Differences from the old ``run_prediction_scan``:

* Predictions are stored in their own versioned table, never as factual
  incidents. An officer may promote one to an incident (human action).
* Every candidate above the threshold is kept (not only the best one).
* A new version is written only when the assessment materially changes
  (score/confidence/exposure/window); otherwise the current row is kept, so
  scheduled scans do not create duplicates.
* Missing weather is recorded as *unavailable*, not as 0 mm.
* A source that could not be reached is reported as unavailable; its existing
  predictions are kept (not expired) until it answers again.
"""

from __future__ import annotations

import threading
from datetime import datetime
from typing import Any

from app.core.logger import logger
from app.services.base import get_myr_now, get_myr_now_iso, require_supabase
from app.services.system.settings_service import setting

TABLE = "hazard_predictions"
_scan_lock = threading.Lock()


def _material_change(prev: dict[str, Any], new: dict[str, Any]) -> bool:
    for key, tol in (("hazard_score", 2), ("confidence", 5), ("projected_within_hours", 3)):
        a, b = prev.get(key), new.get(key)
        if (a is None) != (b is None):
            return True
        if a is not None and b is not None and abs(float(a) - float(b)) > tol:
            return True
    return prev.get("exposed_population") != new.get("exposed_population")


GDACS_MAX_AGE_HOURS = 7 * 24  # alerts last updated longer ago are treated as over
CYCLONE_REACH_KM = 300.0  # a cyclone's point is its centre at sea, not its impact area


def compute_candidates() -> list[dict[str, Any]]:
    """GDACS alerts near Malaysia, scored; return candidates ≥ threshold."""
    return compute_gdacs_candidates()[0]


def compute_gdacs_candidates() -> tuple[list[dict[str, Any]], bool]:
    """(candidates, feed_available). Run Stage A for every active GDACS alert."""
    from agent.nodes.incident.predict_emerging import (
        _coord,
        _hours_since,
        _hours_until,
        compute_hazard_score,
    )
    from app.services.gdacs.gdacs_service import gdacs_status
    from app.services import administrative_area_service as aas
    from app.services.intelligence import hazard_evidence as hz

    radius_km = float(setting("PREDICTION_RADIUS_KM"))
    window_hours = int(setting("PREDICTION_WINDOW_HOURS"))
    threshold = int(setting("PREDICTION_SCORE_THRESHOLD"))
    try:
        from agent.tools.disaster import get_active_alerts

        alerts = get_active_alerts() or []
    except Exception as exc:  # noqa: BLE001
        logger.warning("prediction scan: alert feed unavailable: %s", exc)
        return [], False
    feed_ok = bool(gdacs_status().get("available"))

    out: list[dict[str, Any]] = []
    for alert in alerts:
        if not isinstance(alert, dict):
            continue
        lat, lng = _coord(alert.get("lat")), _coord(alert.get("lng"))
        if lat is None or lng is None:
            continue
        family = hz.hazard_family(alert.get("hazardType"))
        reach = max(radius_km, CYCLONE_REACH_KM) if family == "storm" else radius_km
        area, method = aas.resolve_area_strict(lat, lng, max_nearest_km=reach)
        if area is None:
            continue
        clat, clng = _coord(area.get("centroid_lat")), _coord(area.get("centroid_lng"))
        # A point inside the district boundary is in the district (distance 0),
        # however far its edge is from the centre (large Sabah / Sarawak districts).
        if method == "polygon":
            distance = 0.0
        else:
            distance = aas._haversine_km(lat, lng, clat, clng) if clat is not None and clng is not None else 0.0
        if distance > reach:
            continue
        age = _hours_since(alert.get("date"))
        if age is not None and age > GDACS_MAX_AGE_HOURS:
            continue
        hours_ahead = _hours_until(alert.get("date"))
        if hours_ahead is not None and hours_ahead > float(window_hours):
            continue
        corr = hz.prediction_corroboration(family, lat, lng, window_hours)
        gdacs_affected = alert.get("affectedPopulation")
        score, confidence = compute_hazard_score(
            alert_level=alert.get("alertLevel"),
            distance_km=distance,
            radius_km=reach,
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
                    "radius_km": reach,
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
    return out, feed_ok


# Haze (transboundary smoke) — GDACS does not cover it, so it is detected from
# the CAMS PM2.5 forecast (Open-Meteo air-quality API) at every district centroid.
# Default trigger: 35.5 µg/m³ 24-h mean = AQI 101 "Unhealthy for sensitive groups";
# administrators can move it to AQI 151 / 201 (System Administration → thresholds).
HAZE_PM25_THRESHOLD = 35.5


def haze_signal(times: list[str], pm25: list[float | None], now_local: datetime) -> dict[str, Any] | None:
    """Reduce an hourly PM2.5 series to the haze early-warning signal.

    Uses the trailing 24-h mean ending at each hour from now on. Returns None when
    the series has no usable values. ``hours_until_exceed`` is None when the
    threshold is not reached inside the forecast.
    """
    from agent.tools.weather.air_quality import pm25_to_aqi
    from app.services.system.settings_service import haze_pm25_threshold

    threshold = haze_pm25_threshold()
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
    first = next((h for h, m in means if m >= threshold), None)
    future = [v for v in vals[start:] if v is not None]
    exceed_share = sum(1 for v in future if v >= threshold) / len(future) if future else 0.0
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
    from app.services.system.settings_service import haze_pm25_threshold

    haze_threshold = haze_pm25_threshold()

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
        exposed: list[int] = [a["population"] for a, _ in hits if isinstance(a.get("population"), int)]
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
                    "threshold_pm25_ugm3": haze_threshold,
                    "model": "CAMS PM2.5 forecast, trailing 24-h mean → US EPA AQI",
                },
                "evidence": [
                    {"key": "air_quality", "source": "Open-Meteo air-quality API (CAMS)", "status": "available",
                     "detail": f"{len(hits)} district(s) ≥ {haze_threshold} µg/m³ 24-h mean; peak {worst['peak_pm25_24h']} µg/m³ at {worst['peak_at']}"},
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
        candidates, sources = compute_all_candidates()
        from app.services.intelligence.jps_watch import format_notes

        _last_scan.update(sources=sources, source_notes=format_notes(), scanned_at=get_myr_now_iso())
        written = unchanged = expired = 0
        # A prediction no longer produced by a source that DID answer is expired
        # (kept for audit). Sources that were down keep their rows untouched.
        live = {c["prediction_key"] for c in candidates}
        for prefix, ok in _expiry_prefixes(sources).items():
            if not ok:
                continue
            stale = (
                supabase.table(TABLE).select("id, prediction_key").eq("is_current", True).eq("status", "active")
                .like("prediction_key", f"{prefix}:%").execute()
            ).data or []
            for row in stale:
                if row["prediction_key"] not in live:
                    supabase.table(TABLE).update({"status": "expired"}).eq("id", row["id"]).execute()
                    expired += 1
        failed: list[str] = []
        for cand in candidates:
            # One bad candidate (a write conflict, a timeout) must not stop the others.
            try:
                outcome = _write_candidate(supabase, cand, with_advisory=with_advisory)
            except Exception:  # noqa: BLE001
                logger.exception("prediction write failed for %s", cand.get("prediction_key"))
                failed.append(str(cand.get("prediction_key")))
                continue
            if outcome == "unchanged":
                unchanged += 1
            elif outcome == "written":
                written += 1
            else:
                failed.append(str(cand.get("prediction_key")))
        result = {"status": "ok" if not failed else "partial", "candidates": len(candidates),
                  "written": written, "unchanged": unchanged, "expired": expired, "failed": failed,
                  "sources": sources,
                  "haze_forecast_available": sources["air_quality"],
                  "scanned_at": get_myr_now_iso()}
        _last_scan.update(result=result)
        return result
    except Exception as exc:  # noqa: BLE001
        logger.exception("prediction scan failed")  # full traceback in the server log
        failure = {"status": "failed", "reason": f"Prediction scan failed: {str(exc)[:200]}",
                   "scanned_at": get_myr_now_iso()}
        _last_scan.update(result=failure)
        return failure
    finally:
        _scan_lock.release()


def _write_candidate(supabase: Any, cand: dict[str, Any], *, with_advisory: bool) -> str:
    """Write a new version of one prediction when it materially changed.

    Returns ``"written"``, ``"unchanged"`` or ``"failed"``. Several backend
    processes can scan at once (each runs the scheduler), so a conflicting
    insert is expected: the previous row is made current again only when no
    other scan has already written a current row for this key.
    """
    key = cand["prediction_key"]

    def current() -> dict[str, Any] | None:
        rows = (supabase.table(TABLE).select("*").eq("prediction_key", key)
                .eq("is_current", True).limit(1).execute()).data or []
        return rows[0] if rows else None

    prev = current()
    if prev and not _material_change(prev, cand):
        return "unchanged"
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
           "generated_at": get_myr_now_iso()}
    if prev:
        supabase.table(TABLE).update({"is_current": False}).eq("id", prev["id"]).execute()
    try:
        inserted = supabase.table(TABLE).insert(row).execute()
    except Exception as exc:  # noqa: BLE001
        logger.warning("prediction insert failed for %s: %s", key, exc)
        if prev and current() is None:  # nobody else wrote a newer version: keep the old one
            supabase.table(TABLE).update({"is_current": True}).eq("id", prev["id"]).execute()
        return "failed"
    _alert_officers_of_prediction((inserted.data or [row])[0], prev)
    # Outside the insert's error handling: a push problem must not undo the write.
    try:
        _notify_citizens((inserted.data or [row])[0])
    except Exception as exc:  # noqa: BLE001
        logger.warning("citizen push not queued for %s: %s", key, exc)
    return "written"


#: Hazard score from which officers are told about an early warning.
OFFICER_ALERT_SCORE = 80


def _alert_officers_of_prediction(prediction: dict[str, Any], prev: dict[str, Any] | None) -> None:
    """Tell incident officers when a warning first reaches high risk (not on every rescan)."""
    from app.services.notification import officer_alerts

    score = prediction.get("hazard_score") or 0
    before = (prev or {}).get("hazard_score") or 0
    if score < OFFICER_ALERT_SCORE or before >= OFFICER_ALERT_SCORE:
        return
    hours = prediction.get("projected_within_hours")
    when = "now" if hours == 0 else f"within about {hours} h" if hours is not None else "timing unknown"
    officer_alerts.notify_officers(
        "MANAGE_INCIDENTS",
        title=f"Early warning: {prediction.get('hazard_type') or 'Hazard'} in {prediction.get('district') or prediction.get('state') or 'a district'}",
        message=f"Hazard score {score}/100, expected {when}. Forecast only; not an incident yet.",
        type_="high",
        category="Advisory",
        link=officer_alerts.LINK_INTELLIGENCE,
    )


def _notify_citizens(prediction: dict[str, Any]) -> None:
    """Queue the citizen early-warning push (once per prediction, above the push threshold)."""
    from app.services.notification import push_service

    push_service.push_for_prediction(prediction)


def start_scan() -> dict[str, Any]:
    """Run the scan in a background thread (a full scan can take a minute or two)."""
    if _scan_lock.locked():
        return {"status": "running"}
    threading.Thread(target=run_scan, name="prediction-scan", daemon=True).start()
    return {"status": "started"}


def scan_status() -> dict[str, Any]:
    """Whether a scan is running, and the sources / result of the last one."""
    return {"running": _scan_lock.locked(), **_last_scan}


def compute_all_candidates() -> tuple[list[dict[str, Any]], dict[str, bool]]:
    """Every detector's candidates and whether each data source answered."""
    from app.services.intelligence.forecast_watch import compute_forecast_candidates

    threshold = int(setting("PREDICTION_SCORE_THRESHOLD"))
    forecast, fw = compute_forecast_candidates()
    forecast = [c for c in forecast if c["hazard_score"] >= threshold]
    haze, haze_ok = _haze_scan()
    gdacs, gdacs_ok = compute_gdacs_candidates()
    # What JPS gauges measure now: catches local storms the forecast models miss.
    from app.services.intelligence.jps_watch import compute_observed_candidates

    observed, jps_ok = compute_observed_candidates()
    observed = [c for c in observed if c["hazard_score"] >= threshold]
    sources = {"forecast": fw["forecast"], "river": fw["river"], "fire_satellite": fw["fires"],
               "air_quality": haze_ok, "gdacs": gdacs_ok, "jps_gauges": jps_ok}
    return forecast + haze + gdacs + observed, sources


def _expiry_prefixes(sources: dict[str, bool]) -> dict[str, bool]:
    from app.services.intelligence.forecast_watch import WATCHED

    out = {fam: sources["forecast"] for fam in WATCHED}
    out["haze"] = sources["air_quality"]
    out["gdacs"] = sources["gdacs"]
    # Only when every JPS state answered: a state that could not be read keeps its rows.
    out["observed_flood"] = out["observed_flash_flood"] = bool(sources.get("jps_gauges"))
    return out


_last_scan: dict[str, Any] = {}


def last_scan_sources() -> dict[str, Any]:
    """Source availability from the most recent scan (for the panel)."""
    return dict(_last_scan)


HISTORY_YEARS = 3
PRONE_MIN_EVENTS = 2  # confirmed events of the same hazard group in the area


def attach_history(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Add read-only history context to each prediction: confirmed incidents of
    the same hazard group (flash floods count with floods) in the same district,
    or the same state when the prediction has no district, over the last
    HISTORY_YEARS years. It never changes the score. ``history`` is None when
    incidents could not be read, so "unknown" is not shown as "no history"."""
    from datetime import timedelta

    from app.services.intelligence.accuracy_service import REAL_STATUSES, _group, _state_key

    if not rows:
        return rows
    since = get_myr_now() - timedelta(days=365 * HISTORY_YEARS)
    try:
        incidents = (
            require_supabase().table("incidents")
            .select("state, district, occurred_at, status, disaster_types(name)")
            .in_("status", list(REAL_STATUSES)).gte("occurred_at", since.isoformat()).limit(5000).execute()
        ).data or []
    except Exception as exc:  # noqa: BLE001 — context only; the predictions still list
        logger.warning("prediction history unavailable: %s", exc)
        for row in rows:
            row["history"] = None
        return rows
    events = [
        (_group((i.get("disaster_types") or {}).get("name")), _state_key(i.get("state")),
         str(i.get("district") or "").strip().lower(), str(i.get("occurred_at") or ""))
        for i in incidents
    ]
    for row in rows:
        group, state = _group(row.get("hazard_type")), _state_key(row.get("state"))
        district = str(row.get("district") or "").strip().lower()
        matched = [e for e in events if e[0] == group and e[1] == state and (not district or e[2] == district)]
        count = len(matched)
        row["history"] = {
            "years": HISTORY_YEARS,
            "confirmed_events": count,
            "scope": "district" if district else "state",
            "area": row.get("district") if district else row.get("state"),
            "last_event_at": max((e[3] for e in matched), default=None),
            "prone": count >= PRONE_MIN_EVENTS,
            "label": f"Historically {group.replace('_', ' ')}-prone" if count >= PRONE_MIN_EVENTS else None,
        }
    return rows


def list_current(limit: int = 50) -> list[dict[str, Any]]:
    supabase = require_supabase()
    rows = list(
        (
            supabase.table(TABLE).select("*").eq("is_current", True).eq("status", "active")
            .order("hazard_score", desc=True).order("generated_at", desc=True).limit(limit).execute()
        ).data or []
    )
    rows = attach_history(rows)
    # DOSM poverty and age figures for the district: context only, never the score.
    from app.services.intelligence import district_profile

    try:
        district_profile.attach(rows)
    except Exception as exc:  # noqa: BLE001 — context only; the predictions still list
        logger.warning("district profile lookup failed: %s", exc)
    # JKM's open relief centres in the same districts: context only, never the score.
    from app.services.intelligence import relief_centres

    try:
        relief_centres.attach(rows)
    except Exception as exc:  # noqa: BLE001 — context only; the predictions still list
        logger.warning("relief centre matching failed: %s", exc)
        for row in rows:
            row["relief_centres"] = None
    # Official MET warnings in force for the same hazard and area: context only, never the score.
    from app.services.intelligence import official_warnings

    try:
        return official_warnings.attach(rows, get_myr_now())
    except Exception as exc:  # noqa: BLE001 — context only; the predictions still list
        logger.warning("official warning matching failed: %s", exc)
        for row in rows:
            row["official_warnings"] = None
        return rows


_PUBLIC_FIELDS = (
    "id", "hazard_type", "state", "district", "lat", "lng",
    "projected_within_hours", "confidence", "advisory", "generated_at",
)


def list_public(limit: int = 20) -> list[dict[str, Any]]:
    """Warning-level predictions for the citizen app.

    Only predictions at or above PUSH_PREDICTION_MIN_SCORE — the bar at which
    the system already pushes an AI early warning to citizens — so the app
    never shows a weaker signal than a push would. With pushes off (0), none.
    """
    from app.services.system.settings_service import setting

    minimum = int(setting("PUSH_PREDICTION_MIN_SCORE") or 0)
    if not minimum:
        return []
    out: list[dict[str, Any]] = []
    for row in list_current(200):
        score = row.get("hazard_score")
        if score is None or float(score) < minimum:
            continue
        item = {k: row.get(k) for k in _PUBLIC_FIELDS}
        # "observed" = JPS gauges show it now, not a forecast.
        item["observed"] = (row.get("signals") or {}).get("basis") == "observed"
        out.append(item)
        if len(out) >= limit:
            break
    return out


__all__ = ["run_scan", "list_current", "list_public", "compute_candidates", "compute_gdacs_candidates", "compute_all_candidates",
           "compute_haze_candidates", "last_scan_sources", "start_scan", "scan_status"]
