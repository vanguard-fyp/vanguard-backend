"""Forecast watch: early warnings from forecasts for every district (no GDACS needed).

GDACS rarely issues alerts for Malaysian floods, storms or fires, so waiting
for it means most hazards are never predicted. This watch checks the forecast
at every district centre (as the haze scan does with PM2.5) and raises a
prediction when a hazard's own danger line is forecast to be crossed:

============  ========================================================  =================
hazard        trigger (intensity ≥ 1 fires)                              data
============  ========================================================  =================
flood         max(rain 24 h / heavy, rain 72 h / 1.5×heavy,               Open-Meteo rain,
              river peak vs today / 1.5)                                 GloFAS river flow
flash flood   heaviest hour / 30 mm                                       Open-Meteo rain
landslide     rain 72 h × wet-ground factor / 1.5×heavy, hilly only       rain, past 7 days,
              (district centre ≥ 150 m)                                  elevation
storm         strongest gust / damaging-gust setting                     Open-Meteo gusts
forest fire   max(hot-dry hours in 72 h / 12, satellite detections / 3)  Open-Meteo, NASA FIRMS
drought       max(60 mm / rain in past 30 days, 0.6 / river vs usual),    Open-Meteo rain,
              only when under 10 mm is forecast for 72 h                 GloFAS river flow
============  ========================================================  =================

Score = 55 at the danger line, rising to 85 at twice it (+10 when two independent
sources agree), so the alert threshold setting (default 55) applies to every
hazard alike. One prediction per hazard and state (worst district first), as for
haze. Forecast data is fetched in multi-location batches and reused for
REFRESH_SECONDS, which keeps the free Open-Meteo quota safe on hourly scans.
"""

from __future__ import annotations

import threading
import time
from datetime import UTC, datetime, timedelta, timezone
from typing import Any

from app.core.logger import logger
from app.services.system.settings_service import setting
from app.services.base import get_myr_now_iso

MODEL = "forecast-watch-v1"
REFRESH_SECONDS = 3 * 3600  # forecast models update every few hours
FLASH_BURST_MM_H = 30.0
LANDSLIDE_MIN_ELEVATION_M = 150.0
DROUGHT_30D_RAIN_MM = 60.0
DROUGHT_LOW_FLOW_RATIO = 0.6
DROUGHT_MAX_FORECAST_MM = 10.0
DROUGHT_MAX_30D_RAIN_MM = 120.0  # a month wetter than this is not a drought, whatever the river does
FIRE_HOT_DRY_HOURS = 12
FIRE_DETECTIONS = 3
FIRE_RH_MAX, FIRE_TEMP_MIN = 50.0, 30.0
MIN_RIVER_M3S = 5.0  # ignore tiny streams where small changes are huge ratios
MALAYSIA_BBOX = (99.5, 0.8, 119.5, 7.5)  # west, south, east, north
FIRE_HISTORY_DAYS = 5  # FIRMS area API maximum for this query
STATIC_HEAT_DAYS = 3  # a ~1 km cell burning on 3+ of 5 days is a flare / industrial source, not a wildfire
FIRE_MATCH_KM = 15.0  # used only when a district has no boundary polygon
FIRE_SEARCH_KM = 120.0

# Family → incident type name (so "Create incident" picks the right type).
TYPE_NAME = {
    "flood": "Flood", "flash_flood": "Flash Flood", "landslide": "Landslide",
    "storm": "Severe Storm", "fire": "Forest Fire", "drought": "Drought",
}
WATCHED = tuple(TYPE_NAME)

_lock = threading.Lock()
_cache: dict[str, Any] = {"at": 0.0, "data": None}


def clear_cache() -> None:
    with _lock:
        _cache.update(at=0.0, data=None)


# ---------------------------------------------------------------------------
# Data (batched, cached)
# ---------------------------------------------------------------------------
def fetch_watch_data() -> dict[str, Any]:
    """{"areas", "conditions", "river", "fires", "fetched_at"} for every district centre."""
    now = time.monotonic()
    with _lock:
        cached: dict[str, Any] | None = _cache["data"]
        if cached is not None and now - _cache["at"] < REFRESH_SECONDS:
            return cached
    from agent.tools import weather
    from app.services import administrative_area_service as aas

    areas = [a for a in aas._cached_areas() if a.get("centroid_lat") is not None and a.get("centroid_lng") is not None]
    points = [(float(a["centroid_lat"]), float(a["centroid_lng"])) for a in areas]
    data = {
        "areas": areas,
        "conditions": weather.get_hourly_conditions_batch(points) if points else None,
        "river": weather.get_river_discharge_batch(points) if points else None,
        # 7 days of detections so persistent industrial heat (gas flares) can be told apart.
        "fires": weather.get_fire_hotspots_bbox(*MALAYSIA_BBOX, days=FIRE_HISTORY_DAYS) if points else None,
        "fetched_at": get_myr_now_iso(),
    }
    # Only cache a usable fetch; a failed one is retried on the next scan.
    if data["conditions"] is not None:
        with _lock:
            _cache.update(at=now, data=data)
    return data


# ---------------------------------------------------------------------------
# Pure evaluation of one district
# ---------------------------------------------------------------------------
def _cum(series: list[Any], h: int) -> float:
    return sum(v for v in series[:h] if v is not None)


def _first_hour(series: list[Any], threshold: float, *, cumulative: bool, factor: float = 1.0) -> int | None:
    total = 0.0
    for i, v in enumerate(series):
        if v is None:
            continue
        total = total + v if cumulative else v
        if total * factor >= threshold:
            return i + 1 if cumulative else i
    return None


def _score(intensity: float, agreeing: int) -> int:
    base = 55 + 30 * min(1.0, max(0.0, intensity - 1.0))
    return min(100, round(base + (10 if agreeing >= 2 else 0)))


def _river_peak(river: Any, window_hours: float | None = None) -> tuple[float, int] | None:
    """(peak / today, day offset of first day ≥ 1.5× today) for flowing rivers, within the window."""
    if river is None:
        return None
    vals = river.discharge_m3s
    today = vals[river.today_index] if river.today_index < len(vals) else None
    if today is None or today < MIN_RIVER_M3S:
        return None
    days = int(window_hours // 24) + 1 if window_hours else len(vals)
    vals = vals[: river.today_index + days]
    future = [v for v in vals[river.today_index:] if v is not None]
    if not future:
        return None
    first = next((d for d, v in enumerate(vals[river.today_index:]) if v is not None and v >= 1.5 * today), None)
    return round(max(future) / today, 2), (first if first is not None else -1)


def _river_vs_usual(river: Any) -> float | None:
    if river is None:
        return None
    vals = river.discharge_m3s
    today = vals[river.today_index] if river.today_index < len(vals) else None
    past = sorted(v for v in vals[:river.today_index] if v is not None)
    if today is None or not past or past[len(past) // 2] <= 0:
        return None
    return round(today / past[len(past) // 2], 2)


def evaluate(
    family: str, cond: Any, river: Any = None, fire_count_24h: int | None = None, window_hours: float | None = None
) -> dict[str, Any] | None:
    """Return {intensity, score, confidence, projected_within_hours, signals, agreeing} if the
    hazard's danger line is forecast to be crossed at this district, else None. Pure."""
    if cond is None:
        return None
    heavy = float(setting("RAINFALL_HEAVY_MM_24H"))
    severe = float(setting("WIND_SEVERE_KMH"))
    p = cond.precip_mm
    r24, r72 = round(_cum(p, 24), 1), round(_cum(p, 72), 1)
    terms: list[tuple[float, int | None]] = []  # (intensity, projected hour)
    signals: dict[str, Any] = {}

    if family == "flood":
        signals.update(rainfall_24h_mm=r24, rainfall_72h_mm=r72)
        terms.append((r24 / heavy, _first_hour(p[:24], heavy, cumulative=True)))
        terms.append((r72 / (1.5 * heavy), _first_hour(p, 1.5 * heavy, cumulative=True)))
        rp = _river_peak(river, window_hours)
        if rp:
            signals["river_peak_vs_today"] = rp[0]
            terms.append((rp[0] / 1.5, rp[1] * 24 if rp[1] >= 0 else None))
    elif family == "flash_flood":
        burst = max((v for v in p if v is not None), default=0.0)
        signals["heaviest_hour_mm"] = burst
        terms.append((burst / FLASH_BURST_MM_H, _first_hour(p, FLASH_BURST_MM_H, cumulative=False)))
    elif family == "landslide":
        if cond.elevation_m is None or cond.elevation_m < LANDSLIDE_MIN_ELEVATION_M:
            return None
        wet = 1.0 + min(1.0, (cond.past_7d_rain_mm or 0.0) / (2 * heavy))
        signals.update(rainfall_72h_mm=r72, rain_past_7d_mm=cond.past_7d_rain_mm, elevation_m=cond.elevation_m)
        terms.append((r72 * wet / (1.5 * heavy), _first_hour(p, 1.5 * heavy, cumulative=True, factor=wet)))
    elif family == "storm":
        gmax = max((g for g in cond.gust_kmh if g is not None), default=0.0)
        signals["max_gust_kmh"] = gmax
        terms.append((gmax / severe, _first_hour(cond.gust_kmh, severe, cumulative=False)))
    elif family == "fire":
        hot = [
            1.0 if (rh is not None and t is not None and rh <= FIRE_RH_MAX and t >= FIRE_TEMP_MIN and (pr or 0) < 0.1) else 0.0
            for rh, t, pr in zip(cond.humidity_pct, cond.temperature_c, p, strict=False)
        ]
        n = int(sum(hot))
        signals["hot_dry_hours"] = n
        terms.append((n / FIRE_HOT_DRY_HOURS, _first_hour(hot, FIRE_HOT_DRY_HOURS, cumulative=True)))
        if fire_count_24h is not None:
            signals["fire_detections_24h"] = fire_count_24h
            terms.append((fire_count_24h / FIRE_DETECTIONS, 0 if fire_count_24h else None))
    elif family == "drought":
        if (r72 >= DROUGHT_MAX_FORECAST_MM or cond.past_30d_rain_mm is None
                or cond.past_30d_rain_mm > DROUGHT_MAX_30D_RAIN_MM):
            return None
        signals.update(rain_past_30d_mm=cond.past_30d_rain_mm, rainfall_72h_mm=r72)
        terms.append((DROUGHT_30D_RAIN_MM / max(cond.past_30d_rain_mm, 1.0), 0))
        usual = _river_vs_usual(river)
        if usual is not None:
            signals["river_vs_usual"] = usual
            terms.append((DROUGHT_LOW_FLOW_RATIO / max(usual, 0.01), 0))
    else:
        return None

    if window_hours is not None:  # only what is forecast inside the look-ahead window counts
        terms = [t for t in terms if t[1] is None or t[1] <= window_hours or t[0] < 1.0]
    if not terms:
        return None
    intensity = max(t[0] for t in terms)
    if intensity < 1.0:
        return None
    agreeing = sum(1 for t in terms if t[0] >= 1.0)
    hours = [t[1] for t in terms if t[0] >= 1.0 and t[1] is not None]
    projected = float(min(hours)) if hours else None
    confidence = min(85, 40 + (20 if agreeing >= 2 else 0) + (10 if projected is not None and projected <= 24 else 0)
                     + (10 if family in ("drought", "fire") and agreeing >= 1 else 0))
    return {
        "intensity": round(intensity, 2),
        "score": _score(intensity, agreeing),
        "confidence": confidence,
        "projected_within_hours": projected,
        "signals": signals,
        "agreeing": agreeing,
    }


# ---------------------------------------------------------------------------
# Candidates (one per hazard and state)
# ---------------------------------------------------------------------------
def _fires_by_area(fires: list[dict[str, Any]] | None, areas: list[dict[str, Any]]) -> dict[str, int] | None:
    """Wildfire detections in the last 24 h per area id (None when FIRMS is not available).

    Detections in a ~1 km cell seen on STATIC_HEAT_DAYS or more of the last week are
    persistent heat (gas flares, industry) and are not counted.
    """
    if fires is None:
        return None
    import math

    def when(f: dict[str, Any]) -> datetime | None:
        try:
            return datetime.strptime(f"{f['date']} {int(f['time']):04d}", "%Y-%m-%d %H%M").replace(tzinfo=timezone.utc)
        except (KeyError, TypeError, ValueError):
            return None

    # Low-confidence detections are dropped and repeats of the same pixel / pass removed.
    seen: set[tuple[Any, ...]] = set()
    unique = []
    for f in fires:
        if str(f.get("confidence") or "").lower().startswith("l"):
            continue
        key = (round(f["lat"], 3), round(f["lng"], 3), f.get("date"), f.get("time"))
        if key not in seen:
            seen.add(key)
            unique.append(f)
    fires = unique
    days_by_cell: dict[tuple[float, float], set[str]] = {}
    for f in fires:
        days_by_cell.setdefault((round(f["lat"], 2), round(f["lng"], 2)), set()).add(str(f.get("date")))
    cutoff = datetime.now(UTC) - timedelta(hours=24)
    from app.services.geo import administrative_area_service as aas

    cents = [(a, float(a["centroid_lat"]), float(a["centroid_lng"])) for a in areas]
    counts: dict[str, int] = {}
    for f in fires:
        t = when(f)
        if t is None or t < cutoff or len(days_by_cell[(round(f["lat"], 2), round(f["lng"], 2))]) >= STATIC_HEAT_DAYS:
            continue
        # The three nearest district centres; the fire counts for the one whose boundary
        # contains it (so fires across the border in Indonesia are not counted).
        near: list[tuple[float, dict[str, Any]]] = []
        for area, la, lo in cents:
            if abs(la - f["lat"]) > 1.0 or abs(lo - f["lng"]) > 1.0:
                continue
            d = 6371.0 * 2 * math.asin(math.sqrt(
                math.sin(math.radians(la - f["lat"]) / 2) ** 2
                + math.cos(math.radians(f["lat"])) * math.cos(math.radians(la)) * math.sin(math.radians(lo - f["lng"]) / 2) ** 2))
            if d <= FIRE_SEARCH_KM:
                near.append((d, area))
        near.sort(key=lambda x: x[0])
        for d, area in near[:3]:
            if (aas._point_in_area(f["lat"], f["lng"], area) if area.get("geometry") else d <= FIRE_MATCH_KM):
                aid = str(area.get("id"))
                counts[aid] = counts.get(aid, 0) + 1
                break
    return counts


def compute_forecast_candidates() -> tuple[list[dict[str, Any]], dict[str, bool]]:
    """(candidates, availability by source). Never raises."""
    try:
        data = fetch_watch_data()
    except Exception as exc:  # noqa: BLE001
        logger.warning("forecast watch: data fetch failed: %s", exc)
        return [], {"forecast": False, "river": False, "fires": False}
    areas, conds, rivers = data["areas"], data["conditions"], data["river"]
    available = {"forecast": conds is not None, "river": rivers is not None, "fires": data["fires"] is not None}
    if conds is None:
        return [], available
    fires = _fires_by_area(data["fires"], areas)
    window = float(setting("PREDICTION_WINDOW_HOURS"))

    by_key: dict[tuple[str, str], list[tuple[dict[str, Any], dict[str, Any]]]] = {}
    for i, area in enumerate(areas):
        cond = conds[i] if i < len(conds) else None
        river = rivers[i] if rivers and i < len(rivers) else None
        fire_n = fires.get(str(area.get("id")), 0) if fires is not None else None
        for fam in WATCHED:
            hit = evaluate(fam, cond, river, fire_n, window)
            if hit:
                by_key.setdefault((fam, str(area.get("state"))), []).append((area, hit))

    sources = {
        "forecast": ("weather_forecast", "Open-Meteo forecast (rain, wind, humidity)"),
        "river": ("river_discharge", "Open-Meteo Flood API (GloFAS river flow)"),
        "fires": ("fire_detections", "NASA FIRMS satellite fire detections"),
    }
    uses = {"flood": ("forecast", "river"), "flash_flood": ("forecast",), "landslide": ("forecast",),
            "storm": ("forecast",), "fire": ("forecast", "fires"), "drought": ("forecast", "river")}
    out: list[dict[str, Any]] = []
    for (fam, state), hits in by_key.items():
        hits.sort(key=lambda x: (-x[1]["score"], -x[1]["intensity"]))
        worst_area, worst = hits[0]
        pops: list[int] = [a["population"] for a, _ in hits if isinstance(a.get("population"), int)]
        uncertainty = ["Model forecast for the district centre, not an observation; confirm with MET Malaysia / JPS before acting."]
        if fam in ("flood", "drought") and not available["river"]:
            uncertainty.append("River-flow data unavailable this scan; judged on rainfall only.")
        if fam == "fire" and not available["fires"]:
            uncertainty.append("Satellite fire detections unavailable (FIRMS key not set or service down); judged on fire weather only.")
        if fam == "landslide":
            uncertainty.append("Slope risk uses district-centre elevation as a hill proxy; check JMG landslide-risk maps.")
        if len(pops) < len(hits):
            uncertainty.append("Population is unknown for some affected districts.")
        out.append({
            "prediction_key": f"{fam}:{state}",
            "hazard_type": TYPE_NAME[fam],
            "state": state,
            "district": worst_area.get("district"),
            "administrative_area_id": worst_area.get("id"),
            "lat": float(worst_area["centroid_lat"]),
            "lng": float(worst_area["centroid_lng"]),
            "hazard_score": worst["score"],
            "confidence": worst["confidence"],
            "projected_within_hours": worst["projected_within_hours"],
            "exposed_population": sum(pops) if pops else None,
            "signals": {k: v for k, v in {
                **worst["signals"],
                "hazard_family": fam,
                "intensity_vs_danger_line": worst["intensity"],
                "districts_affected": [a.get("district") for a, _ in hits],
                "heavy_rain_mm_24h": setting("RAINFALL_HEAVY_MM_24H") if fam in ("flood", "landslide") else None,
                "damaging_gust_kmh": setting("WIND_SEVERE_KMH") if fam == "storm" else None,
                "data_fetched_at": data["fetched_at"],
                "model": MODEL,
            }.items() if v is not None},
            "evidence": [
                {"key": sources[s][0], "source": sources[s][1], "status": "available" if available[s] else "unavailable"}
                for s in uses[fam]
            ] + [{"key": "administrative_area", "source": "administrative_areas", "status": "available"}],
            "uncertainty": uncertainty,
        })
    return out, available


__all__ = ["compute_forecast_candidates", "evaluate", "fetch_watch_data", "clear_cache", "WATCHED", "TYPE_NAME", "MODEL"]
