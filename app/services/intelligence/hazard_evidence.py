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

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

from agent.config.settings import agent_settings
from app.core.logger import logger
from app.services.intelligence.contract import AccessConstraint, EvidenceItem

TRAJECTORY_MODEL_VERSION = "exposure-v2"

# ---------------------------------------------------------------------------
# Hazard families
# ---------------------------------------------------------------------------
_FAMILY_KEYWORDS: tuple[tuple[str, str], ...] = (
    ("flash flood", "flood"),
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
    "drought": "Drought develops over weeks, so a 72-hour exposure trend is not modelled; see the rainfall evidence instead.",
    "earthquake": "Earthquake impact is set by the event itself and does not grow with weather; aftershock forecasting is not available in this system.",
    "volcano": "No eruption or ash-dispersion forecast is connected to this system.",
    "structural": "Impact is fixed by the event itself; there is no forecast driver for this hazard type.",
    "other": "No forecast driver is defined for this hazard type.",
}

# Stock keywords that matter for each hazard (matched against resource names).
STOCK_KEYWORDS = {
    "flood": ("boat", "life jacket", "lifejacket", "pump", "food", "water", "bed", "sandbag"),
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


NEEDS: dict[str, tuple[str, ...]] = {
    "flood": ("precip", "river"),
    "landslide": ("precip", "conditions"),
    "storm": ("precip", "conditions"),
    "haze": ("pm25", "conditions"),
    "fire": ("conditions", "pm25"),
    "drought": ("conditions",),
}


# ---------------------------------------------------------------------------
# Collected inputs (I/O)
# ---------------------------------------------------------------------------
@dataclass
class HazardInputs:
    family: str
    precip: Any = None  # HourlyPrecipitation
    conditions: Any = None  # HourlyConditions
    river: Any = None  # RiverDischarge
    pm25: dict[str, Any] | None = None  # {"times", "pm2_5"} incl. previous day
    shelters: list[dict[str, Any]] | None = None
    stock: list[dict[str, Any]] | None = None
    requested: tuple[str, ...] = field(default_factory=tuple)


def collect(family: str, lat: float | None, lng: float | None, hours: int = 72) -> HazardInputs:
    """Fetch only the data this hazard needs. Each fetch fails independently."""
    from agent.tools import weather

    needs = NEEDS.get(family, ())
    out = HazardInputs(family=family, requested=needs)
    if lat is not None and lng is not None:
        if "precip" in needs:
            out.precip = weather.get_hourly_precipitation(lat, lng, hours)
        if "conditions" in needs:
            out.conditions = weather.get_hourly_conditions(lat, lng, hours)
        if "river" in needs:
            out.river = weather.get_river_discharge(lat, lng)
        if "pm25" in needs:
            out.pm25 = weather.get_pm25_series(lat, lng)
        out.shelters = _nearby_shelters(lat, lng)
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


def _count(series: list[Any] | None, h: int, pred) -> int | None:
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


def trajectory(family: str, inputs: HazardInputs, now_key: str | None = None) -> tuple[list[Step], str | None, str | None]:
    """(steps, driver description, reason when no trajectory). Pure given ``inputs``."""
    r_ref = float(agent_settings.RAINFALL_HEAVY_MM_24H)
    severe_gust = float(agent_settings.WIND_SEVERE_KMH)
    precip = inputs.precip.precip_mm if inputs.precip else None
    cond = inputs.conditions
    steps: list[Step] = []

    if family in ("flood", "landslide", "storm"):
        drivers = ["Open-Meteo hourly rainfall"]
        if family == "flood" and inputs.river:
            drivers.append("GloFAS river discharge")
        if family == "storm" and cond:
            drivers.append(f"wind gusts ≥ {severe_gust:.0f} km/h")
        for h in HORIZONS:
            terms: list[float] = []
            parts: list[str] = []
            cum = _cum(precip, h) if h else (0.0 if precip else None)
            if cum is not None:
                terms.append(cum / r_ref)
                parts.append(f"{cum:g} mm rain")
            if family == "flood":
                rv = river_at_offset(inputs.river, h)
                if rv:
                    terms.append(max(0.0, rv[1] - 1.0))
                    parts.append(f"river {rv[0]:,.0f} m³/s ({rv[1]:g}× today)")
            if family == "storm" and cond:
                gusts = _count(cond.gust_kmh, h, lambda g: g >= severe_gust) if h else 0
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

    return [], None, NO_DRIVER_NOTE.get(family, NO_DRIVER_NOTE["other"])


# ---------------------------------------------------------------------------
# Observations for the officer and the LLM
# ---------------------------------------------------------------------------
def observations(family: str, inputs: HazardInputs, now_key: str | None = None) -> dict[str, Any]:
    """Hazard-specific measured values (only what was retrieved; never defaults)."""
    from agent.tools.weather.air_quality import aqi_category

    obs: dict[str, Any] = {"hazard_family": family}
    if inputs.precip:
        p = inputs.precip.precip_mm
        obs["rain_forecast"] = {
            "next_24h_mm": _cum(p, min(24, len(p))),
            "next_72h_mm": _cum(p, len(p)),
            "peak_hourly_mm": max(p) if p else None,
            "heavy_rain_threshold_mm_24h": agent_settings.RAINFALL_HEAVY_MM_24H,
        }
    if inputs.river:
        rv = inputs.river
        vals = [v for v in rv.discharge_m3s if v is not None]
        future = [(d, v) for d, v in zip(rv.dates[rv.today_index:], rv.discharge_m3s[rv.today_index:], strict=False) if v is not None]
        today = rv.discharge_m3s[rv.today_index] if rv.today_index < len(rv.discharge_m3s) else None
        past = sorted(v for v in rv.discharge_m3s[:rv.today_index] if v is not None)
        peak = max(future, key=lambda x: x[1]) if future else None
        obs["river_discharge"] = {
            "today_m3s": today,
            "past_week_median_m3s": past[len(past) // 2] if past else None,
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
            "hours_gusts_at_or_above_severe": sum(1 for g in g_all if g >= agent_settings.WIND_SEVERE_KMH),
            "severe_gust_threshold_kmh": agent_settings.WIND_SEVERE_KMH,
            "min_humidity_24h_pct": min(rh24) if rh24 else None,
            "max_temperature_24h_c": max(t24) if t24 else None,
            "rain_past_7_days_mm": c.past_7d_rain_mm,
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
        word = "Storm-force gusts" if g >= agent_settings.WIND_SEVERE_KMH else "Wind gusts"
        return f"{word} up to {g:.0f} km/h forecast in 24 h"
    if family == "fire" and sc.get("min_humidity_24h_pct") is not None:
        return (f"Hot dry wind: min humidity {sc['min_humidity_24h_pct']:.0f} %, max "
                f"{sc.get('max_temperature_24h_c') or 0:.0f} °C, gusts {sc.get('max_gust_24h_kmh') or 0:.0f} km/h")
    return None


def evidence_items(family: str, inputs: HazardInputs, obs: dict[str, Any], retrieved: str) -> list[EvidenceItem]:
    items: list[EvidenceItem] = []
    req = inputs.requested
    if "river" in req:
        rv = obs.get("river_discharge")
        items.append(EvidenceItem(
            key="river_discharge", label="River discharge (water level proxy)",
            source="Open-Meteo Flood API (GloFAS v4)",
            status="available" if rv else "unavailable",
            retrieved_at=inputs.river.retrieved_at if inputs.river else retrieved,
            detail=(f"today {rv['today_m3s']} m³/s, forecast peak {rv['forecast_peak_m3s']} m³/s on {rv['forecast_peak_date']}"
                    if rv else "No river cell data near the incident."),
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
                    f"rain past 7 days {sc['rain_past_7_days_mm']} mm" if sc else None),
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
    if family in ("storm", "fire") and gust is not None and gust >= agent_settings.WIND_SEVERE_KMH:
        out.append(AccessConstraint(
            code="DAMAGING_WIND", severity="moderate",
            description="Strong gusts may topple trees, block roads and ground boats or drones.",
            source="observed", evidence=f"Open-Meteo max gust {gust:.0f} km/h ≥ {agent_settings.WIND_SEVERE_KMH:.0f} km/h",
        ))
    rv = obs.get("river_discharge") or {}
    ratio = rv.get("peak_vs_today")
    if ratio is not None and ratio >= 1.5:
        out.append(AccessConstraint(
            code="RIVER_RISING", severity="severe" if ratio >= 2 else "moderate",
            description="River flow is forecast to rise; low-lying roads and crossings may flood.",
            source="observed", evidence=f"GloFAS discharge peak {rv.get('forecast_peak_m3s')} m³/s = {ratio}× today",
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
    fire    hot-dry hours in the window / 24
    drought 1 − (rain past 7 days + forecast rain) / 50 mm
    Rain factor is the existing MET-threshold ramp (predict_emerging._rainfall_factor).
    """
    from agent.nodes.incident.predict_emerging import _rainfall_factor

    severe = float(agent_settings.WIND_SEVERE_KMH)
    signals: dict[str, Any] = {}
    parts: list[float] = []
    if inputs.precip is not None:
        rain = _cum(inputs.precip.precip_mm, min(24, len(inputs.precip.precip_mm))) or 0.0
        signals["rainfall_24h_mm"] = round(rain, 1)
        parts.append(_rainfall_factor(rain))
    if family == "flood":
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
        label = "fire weather (humidity, heat, no rain)"
    elif family == "drought":
        c = inputs.conditions
        if c and c.past_7d_rain_mm is not None:
            total = c.past_7d_rain_mm + sum(v for v in c.precip_mm if v is not None)
            signals["rain_past_7d_plus_forecast_mm"] = round(total, 1)
            parts = [max(0.0, 1.0 - total / DROUGHT_RAIN_REFERENCE_MM)]
        label = "rain deficit"
    else:
        label = "rainfall"
    return (max(parts) if parts else None), label, signals


PREDICTION_NEEDS: dict[str, tuple[str, ...]] = {
    "flood": ("precip", "river"),
    "landslide": ("precip",),
    "storm": ("precip", "conditions"),
    "fire": ("conditions",),
    "drought": ("conditions",),
}


def prediction_corroboration(family: str, lat: float, lng: float, hours: int = 72) -> dict[str, Any]:
    """Fetch the hazard's own corroborating data for an alert and reduce it to a factor."""
    from agent.tools import weather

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
    if "precip" in needs:
        inputs.precip = weather.get_hourly_precipitation(lat, lng, hours)
    if "conditions" in needs:
        inputs.conditions = weather.get_hourly_conditions(lat, lng, hours)
    if "river" in needs:
        inputs.river = weather.get_river_discharge(lat, lng)
    factor, label, signals = corroboration_factor(family, inputs)
    sources = {"precip": ("rainfall", "Open-Meteo forecast", inputs.precip),
               "conditions": ("surface_conditions", "Open-Meteo forecast (wind/humidity)", inputs.conditions),
               "river": ("river_discharge", "Open-Meteo Flood API (GloFAS)", inputs.river)}
    evidence = [{"key": sources[n][0], "source": sources[n][1],
                 "status": "available" if sources[n][2] is not None else "unavailable"} for n in needs]
    missing = [sources[n][0].replace("_", " ") for n in needs if sources[n][2] is None]
    uncertainty = [f"Unavailable: {', '.join(missing)}; treated as no corroboration."] if missing else []
    return {"applicable": True, "factor": factor, "label": label, "signals": signals,
            "evidence": evidence, "uncertainty": uncertainty}


__all__ = [
    "TRAJECTORY_MODEL_VERSION",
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
