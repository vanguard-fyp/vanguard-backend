"""Hazard-specific evidence and forecast drivers (exposure-v2).

Different disasters are watched through different measurements:

=============  ===========================================  ===============================
family         evidence fetched                              trajectory driver
=============  ===========================================  ===============================
flood          rainfall + GloFAS river discharge             max(rain term, river term)
landslide      rainfall (+ 7-day antecedent rain)            rain term
storm          rainfall + wind gusts                         max(rain term, gust term)
haze           CAMS PM2.5 → US EPA AQI + wind                AQI(h) / AQI(now)
fire           humidity, temperature, wind, rain, PM2.5      hot-dry hours term
drought        recent and forecast rain, temperature         none (develops over weeks)
earthquake,    none applicable                               none (impact fixed by the event)
structural …
=============  ===========================================  ===============================

Trajectory (all families with a driver): ``exposed(h) = min(district population,
baseline × growth(h))`` with ``growth(0) = 1``. Terms:

* rain term  = cumulative forecast rain(h) / RAINFALL_HEAVY_MM_24H   (as exposure-v1)
* river term = discharge(day of h) / discharge(today) − 1             (rising river only)
* gust term  = hours in (0, h] with gusts ≥ WIND_SEVERE_KMH / 12
* fire term  = hours in (0, h] with RH ≤ 50 %, ≥ 30 °C and no rain / 24
* additive families: growth = 1 + min(1, max(terms)); haze: growth = clamp(AQI(h) / max(AQI(now), 50), 0.5, 2)

These are first-order planning heuristics, shown to the officer as such; the
I/O (``collect``) is separated from the pure functions so each is unit-tested.
"""

from __future__ import annotations

import statistics
import threading
import time

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

from app.core.logger import logger
from app.services.system.settings_service import setting
from app.services.intelligence.contract import AccessConstraint, EvidenceItem

TRAJECTORY_MODEL_VERSION = "exposure-v2"

_FAMILY_KEYWORDS: tuple[tuple[str, str], ...] = (
    ("flash flood", "flash_flood"),
    ("flood", "flood"),
    ("tsunami", "other"),
    ("landslide", "landslide"),
    ("mudslide", "landslide"),
    ("haze", "haze"),
    ("smoke", "haze"),
    ("fire", "fire"),
    ("cyclone", "storm"),
    ("storm", "storm"),
    ("typhoon", "storm"),
    ("wind", "storm"),
    ("drought", "drought"),
    ("earthquake", "earthquake"),
    ("volcan", "volcano"),
    ("collapse", "structural"),
    ("industrial", "structural"),
    ("chemical", "structural"),
)

FAMILY_LABEL = {
    "flood": "Flood",
    "flash_flood": "Flash flood",
    "landslide": "Landslide",
    "storm": "Storm / strong wind",
    "haze": "Haze / air pollution",
    "fire": "Forest fire",
    "drought": "Drought",
    "earthquake": "Earthquake",
    "volcano": "Volcanic activity",
    "structural": "Structural / industrial event",
    "other": "Other hazard",
}

NO_DRIVER_NOTE = {
    "drought": "River flow and soil moisture data could not be retrieved, so no drought trend is shown.",
    "earthquake": "Earthquake impact is set by the event itself and does not grow with weather; aftershock forecasting is not available in this system.",
    "volcano": "No eruption or ash-dispersion forecast is connected to this system.",
    "structural": "Impact is fixed by the event itself; there is no forecast driver for this hazard type.",
    "other": "No forecast driver is defined for this hazard type.",
}

# Stock keywords that matter for each hazard (matched against resource names).
STOCK_KEYWORDS = {
    "flood": ("boat", "life jacket", "lifejacket", "pump", "food", "water", "bed", "sandbag"),
    "flash_flood": ("boat", "life jacket", "lifejacket", "pump", "sandbag", "food", "water"),
    "earthquake": ("trauma", "medical", "stretcher", "tent", "bed", "food", "water"),
    "landslide": ("excavator", "trauma", "medical", "shovel", "stretcher", "food"),
    "storm": ("tarp", "generator", "bed", "food", "water", "chainsaw"),
    "haze": ("mask", "n95", "respirator", "purifier", "medical"),
    "fire": ("extinguisher", "hose", "pump", "water", "mask", "respirator"),
    "drought": ("water", "purification", "tank", "food"),
}

HORIZONS: tuple[int, ...] = (0, 3, 6, 12, 24, 48, 72)
FIRE_RH_MAX = 50.0
FIRE_TEMP_MIN = 30.0
GUST_HOURS_FOR_DOUBLING = 12
FIRE_HOURS_FOR_DOUBLING = 24
UNHEALTHY_AQI = 151
SENSITIVE_AQI = 101
SHELTER_RADIUS_KM = 20.0


def hazard_family(hazard: str | None) -> str:
    text = (hazard or "").strip().lower()
    for keyword, fam in _FAMILY_KEYWORDS:
        if keyword in text:
            return fam
    return "other"


# Families whose trend is driven by forecast rain.
RAIN_FAMILIES = frozenset({"flood", "flash_flood", "landslide", "storm"})
FLASH_BURST_MM_H = 30.0  # an hour of 30 mm+ overwhelms urban drains (planning assumption)
QUAKE_RADIUS_KM = 150.0
HAZARD_DATA_KEYS = frozenset({
    "weather_forecast", "river_discharge", "air_quality", "surface_conditions", "recent_earthquakes", "fire_detections",
})

NEEDS: dict[str, tuple[str, ...]] = {
    "flood": ("precip", "river"),
    "flash_flood": ("precip", "conditions"),
    "earthquake": ("quakes",),
    "landslide": ("precip", "conditions"),
    "storm": ("precip", "conditions"),
    "haze": ("pm25", "conditions"),
    "fire": ("conditions", "pm25", "hotspots"),
    "drought": ("conditions", "river"),
}

# Planning impact radius (km at High severity) by hazard family
FAMILY_RADIUS_KM = {
    "flood": 2.0, "flash_flood": 1.5, "landslide": 0.5, "storm": 3.0, "haze": 10.0, "fire": 2.0,
    "drought": 15.0, "earthquake": 10.0, "volcano": 10.0, "structural": 1.0, "other": 1.0,
}
RIVER_SEARCH_DEG = 0.1  # about 11 km
DROUGHT_RIVER_DAYS = 30  # recent window for "usual" river flow
FIRE_RADIUS_KM = 15.0
LOW_FLOW_RATIO = 0.6

# Plain-language rule behind each trend (shown in the assessment's assumptions).
TREND_EXPLANATION = {
    "flood": "Trend rises with forecast rain (doubles at {rain} mm) or rising river flow (doubles when flow doubles), whichever is higher.",
    "flash_flood": "Trend rises with forecast rain (doubles at {rain} mm in total, or after one hour of {burst} mm or more).",
    "landslide": "Trend rises with forecast rain (doubles at {rain} mm); ground soaked by the past week's rain makes new rain count up to twice as much.",
    "storm": "Trend rises with forecast rain (doubles at {rain} mm) or hours of gusts over {gust} km/h (doubles after 12 h), whichever is higher.",
    "haze": "Trend follows the forecast AQI compared with now (from half to double).",
    "fire": "Trend rises with hot, dry hours (30 °C or more, humidity 50 % or less, no rain; doubles after 24 h).",
    "drought": "Trend rises as river flow drops below today's level (doubles if flow halves); soil moisture is used when river data is missing.",
}


def trend_explanation(family: str, rain_ref: float | None = None) -> str | None:
    """``rain_ref``: the district's heavy-rain line (climatology.rain_reference); the setting if None."""
    text = TREND_EXPLANATION.get(family)
    rain = rain_ref if rain_ref is not None else setting("RAINFALL_HEAVY_MM_24H")
    return text.format(rain=f"{rain:g}", gust=f"{setting('WIND_SEVERE_KMH'):g}",
                       burst=f"{FLASH_BURST_MM_H:g}") if text else None


@dataclass
class HazardInputs:
    family: str
    precip: Any = None  # HourlyPrecipitation
    conditions: Any = None  # HourlyConditions
    river: Any = None  # RiverDischarge
    pm25: dict[str, Any] | None = None  # {"times", "pm2_5"} incl. previous day
    shelters: list[dict[str, Any]] | None = None
    stock: list[dict[str, Any]] | None = None
    hotspots: Any = None  # FireHotspots (NASA FIRMS)
    quakes: Any = None  # RecentQuakes (USGS)
    requested: tuple[str, ...] = field(default_factory=tuple)


# Short-lived cache of external fetches, keyed by source and ~1 km grid cell, so a
# bulk re-assessment (or the prediction scan) does not hit the same feed for every
# nearby incident. Only successful results are cached.
_FETCH_TTL_SECONDS = 600.0
_fetch_cache: dict[tuple[Any, ...], tuple[float, Any]] = {}
_fetch_lock = threading.Lock()


def clear_fetch_cache() -> None:
    with _fetch_lock:
        _fetch_cache.clear()


def _cached_fetch(name: str, lat: float, lng: float, fn: Callable[[], Any]) -> Any:
    key = (name, round(lat, 2), round(lng, 2))
    now = time.monotonic()
    with _fetch_lock:
        hit = _fetch_cache.get(key)
        if hit and hit[0] > now:
            return hit[1]
    try:
        value = fn()
    except Exception as exc:  # noqa: BLE001 — tools should not raise; be safe anyway
        logger.warning("%s fetch failed: %s", name, exc)
        return None
    if value is not None:
        with _fetch_lock:
            _fetch_cache[key] = (now + _FETCH_TTL_SECONDS, value)
    return value


def _river_near(lat: float, lng: float, past_days: int) -> Any:
    """River flow at the point. The river model has no cell at many coastal and small-stream
    points, so fall back to the district's main river, then the largest river close by.
    ``extra["read_at"]`` says when the reading is not from the point itself."""
    from agent.tools import weather
    from app.services.geo import administrative_area_service as aas
    from app.services.intelligence import climatology

    river = weather.get_river_discharge(lat, lng, past_days=past_days)
    if river is not None:
        return river
    area = aas.resolve_area_for_point(lat, lng)
    main = climatology.river_point(area.get("id")) if area else None
    if main is not None:
        river = weather.get_river_discharge(main[0], main[1], past_days=past_days)
        if river is not None:
            river.extra["read_at"] = "the district's main river"
            return river
    step = RIVER_SEARCH_DEG
    ring = [(lat + a * step, lng + b * step) for a in (-1, 0, 1) for b in (-1, 0, 1) if a or b]
    nearby = weather.get_river_discharge_batch(ring, past_days=past_days) or []
    found = [r for r in nearby if r is not None]
    if not found:
        return None
    best = max(found, key=lambda r: statistics.median(v for v in r.discharge_m3s if v is not None))
    best.extra["read_at"] = "the nearest modelled river (about 11 km away)"
    return best


def _fetchers(family: str, needs: tuple[str, ...], lat: float, lng: float, hours: int) -> dict[str, Callable[[], Any]]:
    from agent.tools import disaster, weather

    jobs: dict[str, Callable[[], Any]] = {}
    if "precip" in needs:
        jobs["precip"] = lambda: weather.get_hourly_precipitation(lat, lng, hours)
    if "conditions" in needs:
        jobs["conditions"] = lambda: weather.get_hourly_conditions(lat, lng, hours)
    if "river" in needs:
        days = DROUGHT_RIVER_DAYS if family == "drought" else 7
        jobs["river"] = lambda: _river_near(lat, lng, days)
    if "pm25" in needs:
        jobs["pm25"] = lambda: weather.get_pm25_series(lat, lng)
    if "hotspots" in needs:
        jobs["hotspots"] = lambda: weather.get_fire_hotspots(lat, lng, FIRE_RADIUS_KM)
    if "quakes" in needs:
        jobs["quakes"] = lambda: disaster.get_recent_earthquakes(lat, lng, QUAKE_RADIUS_KM)
    return jobs


def collect(family: str, lat: float | None, lng: float | None, hours: int = 72) -> HazardInputs:
    """Fetch only the data this hazard needs, in parallel. Each fetch fails independently."""
    from concurrent.futures import ThreadPoolExecutor

    needs = NEEDS.get(family, ())
    out = HazardInputs(family=family, requested=needs)
    if lat is not None and lng is not None:
        jobs = _fetchers(family, needs, lat, lng, hours)
        # river differs by family (30-day window for drought), so it is cached per family
        la, lo = float(lat), float(lng)

        def cached(k: str, f: Callable[[], Any]) -> Callable[[], Any]:
            return lambda: _cached_fetch(f"{k}:{family if k == 'river' else ''}:{hours}", la, lo, f)

        jobs = {k: cached(k, f) for k, f in jobs.items()}
        jobs["shelters"] = lambda: _nearby_shelters(lat, lng)
        with ThreadPoolExecutor(max_workers=len(jobs)) as pool:
            futures = {k: pool.submit(f) for k, f in jobs.items()}
            for k, fut in futures.items():
                try:
                    setattr(out, k, fut.result(timeout=60))
                except Exception as exc:  # noqa: BLE001
                    logger.warning("hazard evidence %s unavailable: %s", k, exc)
    out.stock = _relevant_stock(family)
    return out


def _nearby_shelters(lat: float, lng: float) -> list[dict[str, Any]] | None:
    """Real-world refuges and hospitals near the incident (Google Places →
    Geoapify → Overpass; see agent/tools/gis/places.py), nearest first.
    ``None`` when no provider answered, so "no data" is not read as "none"."""
    from agent.tools.gis.places import get_places

    try:
        rows = get_places(lat, lng, SHELTER_RADIUS_KM)
    except Exception as exc:  # noqa: BLE001
        logger.warning("shelter lookup failed: %s", exc)
        return None
    if not rows:
        return None
    return [
        {**r, "distance_km": round(float(r["distance_km"]), 1)}
        for r in rows
        if r.get("category") in ("Shelter", "Hospital")
    ]


def _relevant_stock(family: str) -> list[dict[str, Any]] | None:
    keywords = STOCK_KEYWORDS.get(family)
    if not keywords:
        return []
    try:
        from app.services.base import require_supabase

        rows = (
            require_supabase().table("warehouse_inventory")
            .select("stock_level, min_threshold, resource_types(name, unit), warehouses(name)")
            .execute()
        ).data or []
    except Exception as exc:  # noqa: BLE001
        logger.warning("stock lookup failed: %s", exc)
        return None
    totals: dict[str, dict[str, Any]] = {}
    for r in rows:
        rt = r.get("resource_types") or {}
        name = str(rt.get("name") or "")
        if not name or not any(k in name.lower() for k in keywords):
            continue
        t = totals.setdefault(name, {"name": name, "unit": rt.get("unit"), "stock": 0, "depots_low": 0, "depots": 0})
        t["stock"] += int(r.get("stock_level") or 0)
        t["depots"] += 1
        if int(r.get("stock_level") or 0) <= int(r.get("min_threshold") or 0):
            t["depots_low"] += 1
    return sorted(totals.values(), key=lambda t: t["name"])


# ---------------------------------------------------------------------------
# Pure helpers
# ---------------------------------------------------------------------------
def _now_key() -> str:
    return datetime.now(timezone(timedelta(hours=8))).strftime("%Y-%m-%dT%H:00")


def aqi_by_offset(pm25: dict[str, Any] | None, now_key: str | None = None) -> dict[int, tuple[float, int]]:
    """{hour offset from now: (trailing 24-h mean PM2.5, AQI)} — needs ≥ 12 h of data per window."""
    from agent.tools.weather.air_quality import pm25_to_aqi

    if not pm25:
        return {}
    times = list(pm25.get("times") or [])
    vals = [None if v is None else float(v) for v in pm25.get("pm2_5") or []]
    key = now_key or _now_key()
    start = next((i for i, t in enumerate(times) if t >= key), None)
    if start is None:
        return {}
    out: dict[int, tuple[float, int]] = {}
    for i in range(start, len(vals)):
        window = [v for v in vals[max(0, i - 23):i + 1] if v is not None]
        if len(window) >= 12:
            mean = sum(window) / len(window)
            out[i - start] = (round(mean, 1), pm25_to_aqi(mean))
    return out


def river_at_offset(river: Any, h: int) -> tuple[float, float] | None:
    """(discharge m³/s on the day of hour h, ratio to today) or None."""
    if river is None:
        return None
    vals = river.discharge_m3s
    today = vals[river.today_index] if river.today_index < len(vals) else None
    idx = river.today_index + h // 24
    if today is None or today <= 0 or idx >= len(vals) or vals[idx] is None:
        return None
    return float(vals[idx]), round(float(vals[idx]) / today, 2)


def _count(series: list[Any] | None, h: int, pred: Callable[[Any], bool]) -> int | None:
    if series is None or h > len(series):
        return None
    return sum(1 for v in series[:h] if v is not None and pred(v))


def _cum(series: list[Any] | None, h: int) -> float | None:
    if series is None or h > len(series):
        return None
    return round(sum(v for v in series[:h] if v is not None), 2)


@dataclass
class Step:
    hour_offset: int
    growth: float
    note: str
    cumulative_precip_mm: float | None = None
    driver_value: float | None = None


def trajectory(
    family: str, inputs: HazardInputs, now_key: str | None = None, rain_ref: float | None = None,
) -> tuple[list[Step], str | None, str | None]:
    """(steps, driver description, reason when no trajectory). Pure given ``inputs``.
    ``rain_ref``: the district's heavy-rain line; the setting if None."""
    r_ref = float(rain_ref if rain_ref is not None else setting("RAINFALL_HEAVY_MM_24H"))
    severe_gust = float(setting("WIND_SEVERE_KMH"))
    precip = inputs.precip.precip_mm if inputs.precip else None
    cond = inputs.conditions
    steps: list[Step] = []

    if family in RAIN_FAMILIES:
        drivers = ["Open-Meteo hourly rainfall"]
        # Landslide: ground already soaked by the past week's rain makes new rain count more.
        wet = 1.0
        if family == "landslide" and cond and cond.past_7d_rain_mm is not None:
            wet = 1.0 + min(1.0, cond.past_7d_rain_mm / (2 * r_ref))
            drivers.append(f"wet ground ({cond.past_7d_rain_mm:g} mm in the past 7 days)")
        if family == "flash_flood":
            drivers.append(f"hourly bursts of {FLASH_BURST_MM_H:g} mm+")
        if family == "flood" and inputs.river:
            drivers.append("GloFAS river discharge")
        if family == "storm" and cond:
            drivers.append(f"wind gusts ≥ {severe_gust:.0f} km/h")
        for h in HORIZONS:
            terms: list[float] = []
            parts: list[str] = []
            cum = _cum(precip, h) if h else (0.0 if precip else None)
            if cum is not None:
                terms.append(cum / r_ref * wet)
                parts.append(f"{cum:g} mm rain")
            if family == "flash_flood" and precip is not None and 0 < h <= len(precip):
                burst = max((v for v in precip[:h] if v is not None), default=0.0)
                terms.append(burst / FLASH_BURST_MM_H)
                if burst:
                    parts.append(f"heaviest hour {burst:g} mm")
            if family == "flood":
                rv = river_at_offset(inputs.river, h)
                if rv:
                    terms.append(max(0.0, rv[1] - 1.0))
                    parts.append(f"river {rv[0]:,.0f} m³/s ({rv[1]:g}× today)")
            if family == "storm" and cond:
                gusts = _count(cond.gust_kmh, h, lambda g: float(g) >= severe_gust) if h else 0
                if gusts is not None:
                    terms.append(gusts / GUST_HOURS_FOR_DOUBLING)
                    parts.append(f"{gusts} h of damaging gusts")
            if not terms:
                continue
            steps.append(Step(h, round(1.0 + min(1.0, max(terms)), 3), "; ".join(parts) + " by then", cum))
        if not steps:
            return [], None, "Rainfall and river data could not be retrieved." if family == "flood" else "Weather forecast could not be retrieved."
        return steps, " + ".join(drivers), None

    if family == "haze":
        aqi = aqi_by_offset(inputs.pm25, now_key)
        if 0 not in aqi:
            return [], None, "Air-quality (PM2.5) forecast could not be retrieved."
        base = max(aqi[0][1], 50)
        from agent.tools.weather.air_quality import aqi_category

        for h in HORIZONS:
            if h not in aqi:
                continue
            pm, a = aqi[h]
            g = min(2.0, max(0.5, a / base))
            steps.append(Step(h, round(g, 3), f"AQI {a} ({aqi_category(a)}), PM2.5 {pm:g} µg/m³", driver_value=a))
        return steps, "CAMS PM2.5 forecast → US EPA AQI (24-h mean)", None

    if family == "fire":
        if not cond:
            return [], None, "Humidity / temperature forecast could not be retrieved."

        def hot_dry(i: int) -> bool:
            rh, t = cond.humidity_pct[i], cond.temperature_c[i]
            p = cond.precip_mm[i] if i < len(cond.precip_mm) else None
            return rh is not None and t is not None and rh <= FIRE_RH_MAX and t >= FIRE_TEMP_MIN and (p or 0) < 0.1

        for h in HORIZONS:
            if h > len(cond.humidity_pct):
                continue
            n = sum(1 for i in range(h) if hot_dry(i))
            steps.append(Step(h, round(1.0 + min(1.0, n / FIRE_HOURS_FOR_DOUBLING), 3),
                              f"{n} hot-dry hours (RH ≤ {FIRE_RH_MAX:.0f} %, ≥ {FIRE_TEMP_MIN:.0f} °C, no rain)",
                              driver_value=n))
        return steps, "Open-Meteo humidity, temperature and rain (fire weather)", None

    if family == "drought":
        for h in HORIZONS:
            rv = river_at_offset(inputs.river, h)
            if rv:
                g = min(2.0, max(1.0, 1.0 / rv[1])) if rv[1] > 0 else 2.0
                steps.append(Step(h, round(g, 3), f"river {rv[0]:,.1f} m³/s ({rv[1] * 100:.0f}% of today)", driver_value=rv[0]))
        if steps:
            return steps, "GloFAS river flow (falling flow = worsening drought)", None
        sm = cond.soil_moisture if cond else []
        if sm and sm[0]:
            for h in HORIZONS:
                if h < len(sm) and sm[h]:
                    g = min(2.0, max(1.0, sm[0] / sm[h]))
                    steps.append(Step(h, round(g, 3), f"soil moisture {sm[h]:.2f} m³/m³", driver_value=sm[h]))
            if steps:
                return steps, "Open-Meteo soil moisture (drying soil = worsening drought)", None
        return [], None, NO_DRIVER_NOTE["drought"]

    return [], None, NO_DRIVER_NOTE.get(family, NO_DRIVER_NOTE["other"])


def _hotspot_summary(hs: Any) -> dict[str, Any] | None:
    """Counts of satellite fire detections in the last 24 h vs the 24 h before."""
    if hs is None:
        return None
    from datetime import datetime as _dt

    now = _dt.now(timezone.utc)
    last = prev = 0
    for d in hs.detections:
        try:
            t = _dt.strptime(f"{d['date']} {int(d['time']):04d}", "%Y-%m-%d %H%M").replace(tzinfo=timezone.utc)
        except (KeyError, TypeError, ValueError):
            continue
        age_h = (now - t).total_seconds() / 3600
        if age_h <= 24:
            last += 1
        elif age_h <= 48:
            prev += 1
    frp = [d["frp_mw"] for d in hs.detections if d.get("frp_mw") is not None]
    return {
        "detections_last_24h": last,
        "detections_previous_24h": prev,
        "nearest_km": min((d["km"] for d in hs.detections), default=None),
        "max_fire_power_mw": max(frp) if frp else None,
        "radius_km": hs.radius_km,
        "source": hs.source,
    }


def _magnitude(event: dict[str, Any]) -> float:
    return float(event["mag"])


def _quake_summary(q: Any) -> dict[str, Any] | None:
    """Recent tremors near the incident (aftershock activity)."""
    if q is None:
        return None
    from datetime import datetime as _dt

    now = _dt.now(timezone.utc)
    last24 = [e for e in q.events if (now - _dt.fromisoformat(e["time"])).total_seconds() <= 86400]
    events: list[dict[str, Any]] = list(q.events)
    largest = max(events, key=_magnitude, default=None)
    return {
        "count_7d": len(q.events),
        "count_last_24h": len(last24),
        "largest_magnitude": largest["mag"] if largest else None,
        "largest_km": largest["km"] if largest else None,
        "largest_place": largest["place"] if largest else None,
        "latest_at": q.events[0]["time"] if q.events else None,
        "radius_km": q.radius_km,
        "min_magnitude": q.min_magnitude,
        "source": q.source,
    }


# ---------------------------------------------------------------------------
# Observations for the officer and the LLM
# ---------------------------------------------------------------------------
def observations(
    family: str, inputs: HazardInputs, now_key: str | None = None, rain_ref: float | None = None,
) -> dict[str, Any]:
    """Hazard-specific measured values (only what was retrieved; never defaults).
    ``rain_ref``: the district's heavy-rain line; the setting if None."""
    from agent.tools.weather.air_quality import aqi_category

    obs: dict[str, Any] = {"hazard_family": family}
    if inputs.precip:
        p = inputs.precip.precip_mm
        obs["rain_forecast"] = {
            "next_24h_mm": _cum(p, min(24, len(p))),
            "next_72h_mm": _cum(p, len(p)),
            "peak_hourly_mm": max(p) if p else None,
            "heavy_rain_threshold_mm_24h": rain_ref if rain_ref is not None else setting("RAINFALL_HEAVY_MM_24H"),
        }
    if inputs.river:
        rv = inputs.river
        vals = [v for v in rv.discharge_m3s if v is not None]
        future = [(d, v) for d, v in zip(rv.dates[rv.today_index:], rv.discharge_m3s[rv.today_index:], strict=False) if v is not None]
        today = rv.discharge_m3s[rv.today_index] if rv.today_index < len(rv.discharge_m3s) else None
        past = sorted(v for v in rv.discharge_m3s[:rv.today_index] if v is not None)
        peak = max(future, key=lambda x: x[1]) if future else None
        low = min(future, key=lambda x: x[1]) if future else None
        median = past[len(past) // 2] if past else None
        obs["river_discharge"] = {
            **({"read_at": inputs.river.extra["read_at"]} if inputs.river.extra.get("read_at") else {}),
            "today_m3s": today,
            "recent_median_m3s": median,
            "recent_days": rv.today_index,
            "today_vs_recent_median": round(today / median, 2) if today is not None and median else None,
            "forecast_low_m3s": low[1] if low else None,
            "forecast_peak_m3s": peak[1] if peak else None,
            "forecast_peak_date": peak[0] if peak else None,
            "peak_vs_today": round(peak[1] / today, 2) if peak and today else None,
            "note": "GloFAS modelled discharge at the nearest river cell, not a gauged water level (JPS publicinfobanjir is the official source).",
        } if vals else None
    if inputs.conditions:
        c = inputs.conditions
        first24 = slice(0, min(24, len(c.times)))
        g24 = [g for g in c.gust_kmh[first24] if g is not None]
        g_all = [g for g in c.gust_kmh if g is not None]
        rh24 = [v for v in c.humidity_pct[first24] if v is not None]
        t24 = [v for v in c.temperature_c[first24] if v is not None]
        obs["surface_conditions"] = {
            "max_gust_24h_kmh": max(g24) if g24 else None,
            "max_gust_72h_kmh": max(g_all) if g_all else None,
            "hours_gusts_at_or_above_severe": sum(1 for g in g_all if g >= setting("WIND_SEVERE_KMH")),
            "severe_gust_threshold_kmh": setting("WIND_SEVERE_KMH"),
            "min_humidity_24h_pct": min(rh24) if rh24 else None,
            "max_temperature_24h_c": max(t24) if t24 else None,
            "rain_past_7_days_mm": c.past_7d_rain_mm,
            "soil_moisture_now_m3m3": c.soil_moisture[0] if c.soil_moisture else None,
            "soil_moisture_in_72h_m3m3": next((v for v in reversed(c.soil_moisture) if v is not None), None) if c.soil_moisture else None,
        }
    if inputs.pm25 is not None:
        aqi = aqi_by_offset(inputs.pm25, now_key)
        if aqi:
            now = aqi.get(0)
            peak_h, (peak_pm, peak_aqi) = max(aqi.items(), key=lambda kv: kv[1][1])
            first_unhealthy = next((h for h in sorted(aqi) if aqi[h][1] >= UNHEALTHY_AQI), None)
            obs["air_quality"] = {
                "aqi_now": now[1] if now else None,
                "aqi_now_category": aqi_category(now[1]) if now else None,
                "pm25_24h_mean_now_ugm3": now[0] if now else None,
                "peak_aqi_next_72h": peak_aqi,
                "peak_aqi_category": aqi_category(peak_aqi),
                "peak_in_hours": peak_h,
                "hours_until_unhealthy_aqi_151": first_unhealthy,
                "note": "CAMS model forecast, not DOE APIMS station readings.",
            }
    if "hotspots" in inputs.requested:
        obs["satellite_fire_detections"] = _hotspot_summary(inputs.hotspots)
    if "quakes" in inputs.requested:
        obs["recent_earthquakes"] = _quake_summary(inputs.quakes)
    if inputs.shelters is not None:
        refuges = [s for s in inputs.shelters if s.get("category") == "Shelter"]
        hospitals = [s for s in inputs.shelters if s.get("category") == "Hospital"]
        obs["shelters_within_20km"] = {
            "count": len(refuges),
            "evacuation_centres": sum(1 for s in refuges if s.get("kind") == "Evacuation centre"),
            "community_halls": sum(1 for s in refuges if s.get("kind") != "Evacuation centre"),
            "hospitals": len(hospitals),
            "nearest": [{"name": s.get("name"), "km": s.get("distance_km"), "kind": s.get("kind")} for s in refuges[:3]],
            "nearest_hospital": (
                {"name": hospitals[0].get("name"), "km": hospitals[0].get("distance_km")} if hospitals else None
            ),
            "source": refuges[0].get("source") if refuges else (hospitals[0].get("source") if hospitals else None),
            "note": "Real-world places (map data). Open/closed status and capacity are not known; "
                    "community halls may or may not be activated as relief centres (PPS).",
        }
    if inputs.stock is not None and family in STOCK_KEYWORDS:
        obs["relevant_stock"] = inputs.stock
    return obs


def weather_condition_text(family: str, obs: dict[str, Any]) -> str | None:
    """Scoring input for the risk model's weather factor (keyword-matched there)."""
    aq = obs.get("air_quality") or {}
    sc = obs.get("surface_conditions") or {}
    if family == "haze" and aq.get("aqi_now") is not None:
        return f"Haze, AQI {aq['aqi_now']} ({aq['aqi_now_category']}); peak AQI {aq['peak_aqi_next_72h']} forecast"
    if family == "storm" and sc.get("max_gust_24h_kmh") is not None:
        g = sc["max_gust_24h_kmh"]
        word = "Storm-force gusts" if g >= setting("WIND_SEVERE_KMH") else "Wind gusts"
        return f"{word} up to {g:.0f} km/h forecast in 24 h"
    rv = obs.get("river_discharge") or {}
    if family == "drought" and (sc.get("rain_past_7_days_mm") is not None or rv.get("today_vs_recent_median") is not None):
        parts = []
        if sc.get("rain_past_7_days_mm") is not None:
            parts.append(f"{sc['rain_past_7_days_mm']:g} mm rain in 7 days")
        if rv.get("today_vs_recent_median") is not None:
            parts.append(f"river at {rv['today_vs_recent_median'] * 100:.0f}% of usual")
        return "Dry spell: " + ", ".join(parts)
    if family == "fire" and sc.get("min_humidity_24h_pct") is not None:
        return (f"Hot dry wind: min humidity {sc['min_humidity_24h_pct']:.0f} %, max "
                f"{sc.get('max_temperature_24h_c') or 0:.0f} °C, gusts {sc.get('max_gust_24h_kmh') or 0:.0f} km/h")
    return None


def evidence_items(family: str, inputs: HazardInputs, obs: dict[str, Any], retrieved: str) -> list[EvidenceItem]:
    items: list[EvidenceItem] = []
    req = inputs.requested
    if "river" in req:
        rv = obs.get("river_discharge")
        drought = family == "drought"
        detail = None
        if rv and drought:
            detail = (f"today {rv['today_m3s']} m³/s vs {rv['recent_days']}-day median {rv['recent_median_m3s']} m³/s; "
                      f"forecast low {rv['forecast_low_m3s']} m³/s")
        elif rv:
            detail = f"today {rv['today_m3s']} m³/s, forecast peak {rv['forecast_peak_m3s']} m³/s on {rv['forecast_peak_date']}"
        if rv and detail and rv.get("read_at"):
            detail += f" (read at {rv['read_at']})"
        items.append(EvidenceItem(
            key="river_discharge",
            label="River flow vs usual (low-flow check)" if drought else "River discharge (water level proxy)",
            source="Open-Meteo Flood API (GloFAS v4)",
            status="available" if rv else "unavailable",
            retrieved_at=inputs.river.retrieved_at if inputs.river else retrieved,
            detail=detail or "No river cell data near the incident.",
        ))
    if "quakes" in req:
        eq = obs.get("recent_earthquakes")
        items.append(EvidenceItem(
            key="recent_earthquakes", label=f"Earthquakes within {QUAKE_RADIUS_KM:.0f} km, last 7 days",
            source="USGS earthquake catalogue (M2.5+)",
            status="available" if eq else "unavailable",
            retrieved_at=inputs.quakes.retrieved_at if inputs.quakes else retrieved,
            detail=((f"{eq['count_7d']} event(s), {eq['count_last_24h']} in the last 24 h"
                     + (f"; largest M{eq['largest_magnitude']:g} at {eq['largest_km']} km" if eq.get("largest_magnitude") else ""))
                    if eq else "USGS feed could not be reached."),
        ))
    if "hotspots" in req:
        fd = obs.get("satellite_fire_detections")
        items.append(EvidenceItem(
            key="fire_detections", label=f"Satellite fire detections within {FIRE_RADIUS_KM:.0f} km",
            source="NASA FIRMS (VIIRS 375 m)",
            status="available" if fd else "unavailable",
            retrieved_at=inputs.hotspots.retrieved_at if inputs.hotspots else retrieved,
            detail=(f"{fd['detections_last_24h']} in the last 24 h, {fd['detections_previous_24h']} the day before"
                    + (f"; nearest {fd['nearest_km']} km" if fd.get("nearest_km") is not None else "")
                    if fd else "Not available (FIRMS_MAP_KEY not set or service unreachable)."),
        ))
    if "pm25" in req:
        aq = obs.get("air_quality")
        items.append(EvidenceItem(
            key="air_quality", label="Air quality index (PM2.5 → AQI)",
            source="Open-Meteo Air Quality API (CAMS)",
            status="available" if aq else "unavailable",
            retrieved_at=retrieved,
            detail=(f"AQI now {aq['aqi_now']} ({aq['aqi_now_category']}); peak {aq['peak_aqi_next_72h']} in {aq['peak_in_hours']} h"
                    if aq else "Air-quality forecast could not be retrieved."),
        ))
    if "conditions" in req:
        sc = obs.get("surface_conditions")
        items.append(EvidenceItem(
            key="surface_conditions", label="Wind, humidity and temperature forecast",
            source="Open-Meteo forecast API",
            status="available" if sc else "unavailable",
            retrieved_at=inputs.conditions.retrieved_at if inputs.conditions else retrieved,
            detail=(f"max gust 24 h {sc['max_gust_24h_kmh']} km/h; min humidity {sc['min_humidity_24h_pct']} %; "
                    f"rain past 7 days {sc['rain_past_7_days_mm']} mm"
                    + (f"; soil moisture {sc['soil_moisture_now_m3m3']} m³/m³" if sc.get("soil_moisture_now_m3m3") is not None else "")
                    if sc else None),
        ))
    sh = obs.get("shelters_within_20km")
    items.append(EvidenceItem(
        key="shelters", label=f"Relief shelters and hospitals within {SHELTER_RADIUS_KM:.0f} km",
        source=f"{(sh or {}).get('source') or 'Real-world places'} (agent/tools/gis/places.py)",
        status="available" if sh is not None else "unavailable",
        retrieved_at=retrieved,
        detail=(
            f"{sh['count']} possible refuge(s) ({sh['evacuation_centres']} mapped evacuation centre(s), "
            f"{sh['community_halls']} community hall(s)); {sh['hospitals']} hospital(s)"
            + (f"; nearest hospital {sh['nearest_hospital']['name']} ({sh['nearest_hospital']['km']} km)" if sh.get("nearest_hospital") else "")
            + ". Open/closed status and capacity not known."
            if sh is not None else None
        ),
    ))
    if family in STOCK_KEYWORDS:
        stock = obs.get("relevant_stock")
        items.append(EvidenceItem(
            key="relevant_stock", label=f"Stock relevant to {FAMILY_LABEL[family].lower()}",
            source="vanguard.warehouse_inventory",
            status="available" if stock else ("partial" if stock == [] else "unavailable"),
            retrieved_at=retrieved,
            detail=("; ".join(f"{s['name']}: {s['stock']:,} {s['unit'] or ''}".strip() for s in stock[:4])
                    if stock else "No matching items held in any depot." if stock == [] else None),
        ))
    return items


def access_constraints(family: str, obs: dict[str, Any]) -> list[AccessConstraint]:
    out: list[AccessConstraint] = []
    aq = obs.get("air_quality") or {}
    peak = aq.get("peak_aqi_next_72h")
    if peak is not None and peak >= UNHEALTHY_AQI:
        out.append(AccessConstraint(
            code="UNHEALTHY_AIR", severity="severe" if peak >= 201 else "moderate",
            description="Responders outdoors need respiratory protection (N95 or better).",
            source="observed", evidence=f"CAMS forecast peak AQI {peak} ({aq.get('peak_aqi_category')})",
        ))
    sc = obs.get("surface_conditions") or {}
    gust = sc.get("max_gust_72h_kmh")
    if family in ("storm", "fire") and gust is not None and gust >= setting("WIND_SEVERE_KMH"):
        out.append(AccessConstraint(
            code="DAMAGING_WIND", severity="moderate",
            description="Strong gusts may topple trees, block roads and ground boats or drones.",
            source="observed", evidence=f"Open-Meteo max gust {gust:.0f} km/h ≥ {setting("WIND_SEVERE_KMH"):.0f} km/h",
        ))
    rv = obs.get("river_discharge") or {}
    ratio = rv.get("peak_vs_today")
    if ratio is not None and ratio >= 1.5:
        out.append(AccessConstraint(
            code="RIVER_RISING", severity="severe" if ratio >= 2 else "moderate",
            description="River flow is forecast to rise; low-lying roads and crossings may flood.",
            source="observed", evidence=f"GloFAS discharge peak {rv.get('forecast_peak_m3s')} m³/s = {ratio}× today",
        ))
    usual = rv.get("today_vs_recent_median")
    if family == "drought" and usual is not None and usual <= LOW_FLOW_RATIO:
        out.append(AccessConstraint(
            code="LOW_RIVER_FLOW", severity="moderate",
            description="River flow is well below usual; river-fed water supply may run short.",
            source="observed", evidence=f"GloFAS flow today {rv.get('today_m3s')} m³/s = {usual * 100:.0f}% of the recent median",
        ))
    eq = obs.get("recent_earthquakes") or {}
    if family == "earthquake" and eq.get("count_last_24h"):
        out.append(AccessConstraint(
            code="AFTERSHOCKS", severity="moderate",
            description="Tremors continue; check buildings and bridges before teams enter.",
            source="observed", evidence=f"USGS: {eq['count_last_24h']} event(s) M{eq['min_magnitude']:g}+ within {eq['radius_km']:.0f} km in 24 h",
        ))
    fd = obs.get("satellite_fire_detections") or {}
    if fd.get("detections_last_24h") and fd.get("nearest_km") is not None and fd["nearest_km"] <= 5:
        out.append(AccessConstraint(
            code="ACTIVE_FIRE_NEARBY", severity="severe",
            description="Active fire detected near the incident; approach routes may be cut by fire or smoke.",
            source="observed", evidence=f"NASA FIRMS: {fd['detections_last_24h']} detection(s) in 24 h, nearest {fd['nearest_km']} km",
        ))
    return out


# ---------------------------------------------------------------------------
# Corroboration for early-warning predictions (GDACS alerts)
# ---------------------------------------------------------------------------
DROUGHT_RAIN_REFERENCE_MM = 50.0  # past 7 days + next 72 h; less rain → stronger drought signal


def corroboration_factor(family: str, inputs: HazardInputs) -> tuple[float | None, str, dict[str, Any]]:
    """(0-1 factor or None when unavailable, label, signals) from the hazard's own data.

    flood   max(rain factor, river rise) — rise = peak discharge / today − 1, capped at 1
    storm   max(rain factor, (max gust − 40) / (2 × severe − 40))
    fire    max(hot-dry hours / 24, satellite detections in 24 h / 10)
    drought max(1 − (rain past 7 days + forecast rain) / 50 mm, 1 − river flow / usual flow)
    Rain factor is the existing MET-threshold ramp (predict_emerging._rainfall_factor).
    """
    from agent.nodes.incident.predict_emerging import _rainfall_factor

    severe = float(setting("WIND_SEVERE_KMH"))
    signals: dict[str, Any] = {}
    parts: list[float] = []
    if inputs.precip is not None:
        rain = _cum(inputs.precip.precip_mm, min(24, len(inputs.precip.precip_mm))) or 0.0
        signals["rainfall_24h_mm"] = round(rain, 1)
        parts.append(_rainfall_factor(rain))
    if family == "flash_flood":
        burst = max((v for v in (inputs.precip.precip_mm if inputs.precip else []) if v is not None), default=None)
        if burst is not None:
            signals["heaviest_hour_mm"] = burst
            parts.append(min(1.0, burst / FLASH_BURST_MM_H))
        label = "rainfall and hourly bursts"
    elif family == "flood":
        obs = observations("flood", inputs).get("river_discharge") or {}
        ratio = obs.get("peak_vs_today")
        if ratio is not None:
            signals["river_peak_vs_today"] = ratio
            signals["river_peak_m3s"] = obs.get("forecast_peak_m3s")
            parts.append(min(1.0, max(0.0, ratio - 1.0)))
        label = "rainfall and river discharge"
    elif family == "storm":
        c = inputs.conditions
        gusts = [g for g in (c.gust_kmh if c else []) if g is not None]
        if gusts:
            signals["max_gust_kmh"] = max(gusts)
            parts.append(min(1.0, max(0.0, (max(gusts) - 40.0) / (2 * severe - 40.0))))
        label = "wind gusts and rainfall"
    elif family == "fire":
        steps, _, _ = trajectory("fire", inputs)
        if steps:
            hot = int(steps[-1].driver_value or 0)
            signals["hot_dry_hours"] = hot
            parts.append(min(1.0, hot / FIRE_HOURS_FOR_DOUBLING))
        fd = _hotspot_summary(inputs.hotspots)
        if fd is not None:
            signals["fire_detections_24h"] = fd["detections_last_24h"]
            parts.append(min(1.0, fd["detections_last_24h"] / 10))
        label = "satellite fire detections and fire weather"
    elif family == "drought":
        c = inputs.conditions
        if c and c.past_7d_rain_mm is not None:
            total = c.past_7d_rain_mm + sum(v for v in c.precip_mm if v is not None)
            signals["rain_past_7d_plus_forecast_mm"] = round(total, 1)
            parts = [max(0.0, 1.0 - total / DROUGHT_RAIN_REFERENCE_MM)]
        usual = (observations("drought", inputs).get("river_discharge") or {}).get("today_vs_recent_median")
        if usual is not None:
            signals["river_vs_usual"] = usual
            parts.append(min(1.0, max(0.0, 1.0 - usual)))
        label = "rain deficit and river low flow"
    else:
        label = "rainfall"
    return (max(parts) if parts else None), label, signals


PREDICTION_NEEDS: dict[str, tuple[str, ...]] = {
    "flood": ("precip", "river"),
    "flash_flood": ("precip",),
    "landslide": ("precip",),
    "storm": ("precip", "conditions"),
    "fire": ("conditions", "hotspots"),
    "drought": ("conditions", "river"),
}


def prediction_corroboration(family: str, lat: float, lng: float, hours: int = 72) -> dict[str, Any]:
    """Fetch the hazard's own corroborating data for an alert and reduce it to a factor."""

    needs = PREDICTION_NEEDS.get(family)
    if needs is None:
        return {
            "applicable": False, "factor": None, "label": "none applicable", "signals": {},
            "evidence": [], "uncertainty": [
                f"No weather or environmental signal corroborates a {FAMILY_LABEL.get(family, family).lower()} alert; "
                "score uses alert level, proximity and exposure only."
            ],
        }
    inputs = HazardInputs(family=family, requested=needs)
    # Same cached fetchers as the incident assessment (shared ~1 km / 10 min cache).
    for k, f in _fetchers(family, needs, lat, lng, hours).items():
        setattr(inputs, k, _cached_fetch(f"{k}:{family if k == 'river' else ''}:{hours}", lat, lng, f))
    factor, label, signals = corroboration_factor(family, inputs)
    sources = {"precip": ("rainfall", "Open-Meteo forecast", inputs.precip),
               "conditions": ("surface_conditions", "Open-Meteo forecast (wind/humidity)", inputs.conditions),
               "river": ("river_discharge", "Open-Meteo Flood API (GloFAS)", inputs.river),
               "hotspots": ("fire_detections", "NASA FIRMS", inputs.hotspots)}
    evidence = [{"key": sources[n][0], "source": sources[n][1],
                 "status": "available" if sources[n][2] is not None else "unavailable"} for n in needs]
    missing = [sources[n][0].replace("_", " ") for n in needs if sources[n][2] is None]
    uncertainty = [f"Unavailable: {', '.join(missing)}; treated as no corroboration."] if missing else []
    return {"applicable": True, "factor": factor, "label": label, "signals": signals,
            "evidence": evidence, "uncertainty": uncertainty}


__all__ = [
    "TRAJECTORY_MODEL_VERSION",
    "RAIN_FAMILIES",
    "clear_fetch_cache",
    "FAMILY_RADIUS_KM",
    "trend_explanation",
    "corroboration_factor",
    "prediction_corroboration",
    "HazardInputs",
    "Step",
    "access_constraints",
    "aqi_by_offset",
    "collect",
    "evidence_items",
    "hazard_family",
    "observations",
    "river_at_offset",
    "trajectory",
    "weather_condition_text",
]
