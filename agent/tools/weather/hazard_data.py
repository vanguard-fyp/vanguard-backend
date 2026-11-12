"""Hazard-specific observations from Open-Meteo (agent-only external integration).

Each hazard type needs different evidence:

* flood            → GloFAS river discharge (Open-Meteo Flood API) + rainfall
* storm / cyclone  → wind speed and gusts
* forest fire      → humidity, temperature, wind, recent rainfall
* haze             → CAMS PM2.5 (see ``air_quality.py``)

Every function returns None when the service is unreachable or the payload is
unusable; values that are missing in a series stay ``None`` (never zero-filled).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from collections.abc import Callable
from typing import Any

import time

import httpx

from app.core.logger import logger

_FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
_FLOOD_URL = "https://flood-api.open-meteo.com/v1/flood"
_TIMEOUT_SECONDS = 10.0
_TZ = "Asia/Kuala_Lumpur"


def _num(v: Any) -> float | None:
    try:
        return None if v is None else float(v)
    except (TypeError, ValueError):
        return None


@dataclass
class HourlyConditions:
    """Hourly surface conditions from the current hour onward, plus recent rainfall."""

    times: list[str]
    wind_kmh: list[float | None]
    gust_kmh: list[float | None]
    humidity_pct: list[float | None]
    temperature_c: list[float | None]
    precip_mm: list[float | None]
    past_7d_rain_mm: float | None
    retrieved_at: str
    soil_moisture: list[float | None] = field(default_factory=list)  # m³/m³, top 0-7 cm
    past_30d_rain_mm: float | None = None
    elevation_m: float | None = None
    source_url: str = _FORECAST_URL
    timezone: str = _TZ


_CONDITIONS_HOURLY = "wind_speed_10m,wind_gusts_10m,relative_humidity_2m,temperature_2m,precipitation,soil_moisture_0_to_7cm"
_BATCH = 50  # locations per multi-location request


def _conditions_params(lats: str, lngs: str, hours: int) -> dict[str, Any]:
    return {
        "latitude": lats,
        "longitude": lngs,
        "hourly": _CONDITIONS_HOURLY,
        "forecast_hours": max(1, min(int(hours), 168)),
        "daily": "precipitation_sum",
        "past_days": 30,
        "forecast_days": 1,
        "timezone": _TZ,
    }


def _parse_conditions(body: dict[str, Any], hours: int) -> HourlyConditions | None:
    hourly = body.get("hourly") or {}
    times = [str(t) for t in hourly.get("time") or []]
    # past_days also prepends past hours to the hourly block on some API
    # versions; start from the current local hour so index 0 is "now".
    tz_now = _local_hour_key()
    start = next((i for i, t in enumerate(times) if t >= tz_now), 0) if times else 0

    def col(name: str) -> list[float | None]:
        return [_num(v) for v in (hourly.get(name) or [])][start:start + hours]

    daily = body.get("daily") or {}
    d_times = [str(t) for t in daily.get("time") or []]
    d_rain = [_num(v) for v in daily.get("precipitation_sum") or []]
    today = tz_now[:10]
    past = [r for t, r in zip(d_times, d_rain, strict=False) if t < today and r is not None]
    out = HourlyConditions(
        times=times[start:start + hours],
        wind_kmh=col("wind_speed_10m"),
        gust_kmh=col("wind_gusts_10m"),
        humidity_pct=col("relative_humidity_2m"),
        temperature_c=col("temperature_2m"),
        precip_mm=col("precipitation"),
        soil_moisture=col("soil_moisture_0_to_7cm"),
        past_7d_rain_mm=round(sum(past[-7:]), 1) if len(past) >= 7 else None,
        past_30d_rain_mm=round(sum(past), 1) if len(past) >= 28 else None,
        elevation_m=_num(body.get("elevation")),
        retrieved_at=datetime.now(UTC).isoformat(),
    )
    return out if out.times else None


def get_hourly_conditions(lat: float, lng: float, hours: int = 72) -> HourlyConditions | None:
    """Wind, gusts, humidity, temperature and rain for the next ``hours`` hours (+ past 30 days' rain)."""
    try:
        with httpx.Client(timeout=_TIMEOUT_SECONDS) as client:
            resp = client.get(_FORECAST_URL, params=_conditions_params(str(lat), str(lng), hours))
            resp.raise_for_status()
            body = resp.json()
    except Exception as exc:  # noqa: BLE001 — tool must never raise
        logger.warning("hourly conditions unavailable for (%s, %s): %s", lat, lng, exc)
        return None
    try:
        return _parse_conditions(body, hours)
    except Exception as exc:  # noqa: BLE001
        logger.warning("could not parse hourly conditions for (%s, %s): %s", lat, lng, exc)
        return None


_BATCH_RETRY_SECONDS = 3.0


def _batched(
    points: list[tuple[float, float]],
    url: str,
    params_for: Callable[[str, str], dict[str, Any]],
    parse: Callable[[dict[str, Any]], Any],
) -> list[Any] | None:
    """Multi-location requests (Open-Meteo accepts comma lists). None only when every request
    failed; a request that fails twice leaves just its own locations empty."""
    out: list[Any] = []
    answered = False
    with httpx.Client(timeout=30.0) as client:
        for i in range(0, len(points), _BATCH):
            chunk = points[i:i + _BATCH]
            body: Any = None
            for attempt in range(2):
                try:
                    resp = client.get(url, params=params_for(
                        ",".join(f"{la:.4f}" for la, _ in chunk), ",".join(f"{lo:.4f}" for _, lo in chunk)))
                    resp.raise_for_status()
                    body = resp.json()
                    answered = True
                    break
                except Exception as exc:  # noqa: BLE001
                    logger.warning("batch request to %s failed (attempt %d): %s", url, attempt + 1, exc)
                    if attempt == 0:
                        time.sleep(_BATCH_RETRY_SECONDS)
            items = body if isinstance(body, list) else ([body] if body is not None else [])
            for j in range(len(chunk)):
                try:
                    out.append(parse(items[j]) if j < len(items) else None)
                except Exception:  # noqa: BLE001 — one bad location never drops the rest
                    out.append(None)
    return out if answered else None


def get_hourly_conditions_batch(points: list[tuple[float, float]], hours: int = 72) -> list[HourlyConditions | None] | None:
    """Conditions for many points in a few requests, in input order (None = service down)."""
    return _batched(points, _FORECAST_URL, lambda la, lo: _conditions_params(la, lo, hours),
                    lambda body: _parse_conditions(body, hours))


@dataclass
class DailyMaxTemperature:
    """Daily maximum air temperature (2 m, model) for recent and coming days, local dates."""

    dates: list[str]
    max_c: list[float | None]
    retrieved_at: str
    source_url: str = _FORECAST_URL


def _parse_daily_max(body: dict[str, Any]) -> DailyMaxTemperature | None:
    daily = body.get("daily") or {}
    dates = [str(t) for t in daily.get("time") or []]
    values = [_num(v) for v in daily.get("temperature_2m_max") or []]
    if not dates or all(v is None for v in values):
        return None
    return DailyMaxTemperature(dates=dates, max_c=values, retrieved_at=datetime.now(UTC).isoformat())


def get_daily_max_temperature_batch(
    points: list[tuple[float, float]], past_days: int = 2, forecast_days: int = 3
) -> list[DailyMaxTemperature | None] | None:
    """Daily max temperature for many points, in input order (None = service down)."""
    return _batched(
        points, _FORECAST_URL,
        lambda la, lo: {"latitude": la, "longitude": lo, "daily": "temperature_2m_max",
                        "past_days": past_days, "forecast_days": forecast_days, "timezone": _TZ},
        _parse_daily_max,
    )


def _local_hour_key() -> str:
    from datetime import timedelta, timezone

    return datetime.now(timezone(timedelta(hours=8))).strftime("%Y-%m-%dT%H:00")


@dataclass
class RiverDischarge:
    """Daily modelled river discharge (GloFAS v4 via Open-Meteo) at the nearest river cell.

    ``today_index`` points at today's value; earlier entries are the recent past.
    This is modelled discharge in m³/s, not a gauged water level.
    """

    dates: list[str]
    discharge_m3s: list[float | None]
    today_index: int
    retrieved_at: str
    source_url: str = _FLOOD_URL
    extra: dict[str, Any] = field(default_factory=dict)


def _parse_river(body: dict[str, Any]) -> RiverDischarge | None:
    daily = body.get("daily") or {}
    dates = [str(t) for t in daily.get("time") or []]
    values = [_num(v) for v in daily.get("river_discharge") or []]
    if not dates or all(v is None for v in values):
        return None
    today = _local_hour_key()[:10]
    idx = next((i for i, d in enumerate(dates) if d >= today), len(dates) - 1)
    return RiverDischarge(dates=dates, discharge_m3s=values, today_index=idx,
                          retrieved_at=datetime.now(UTC).isoformat())


def get_river_discharge(lat: float, lng: float, past_days: int = 7, forecast_days: int = 7) -> RiverDischarge | None:
    params = {
        "latitude": lat,
        "longitude": lng,
        "daily": "river_discharge",
        "past_days": past_days,
        "forecast_days": forecast_days,
    }
    try:
        with httpx.Client(timeout=_TIMEOUT_SECONDS) as client:
            resp = client.get(_FLOOD_URL, params=params)
            resp.raise_for_status()
            body = resp.json()
    except Exception as exc:  # noqa: BLE001
        logger.warning("river discharge unavailable for (%s, %s): %s", lat, lng, exc)
        return None
    try:
        return _parse_river(body)
    except Exception as exc:  # noqa: BLE001
        logger.warning("could not parse river discharge for (%s, %s): %s", lat, lng, exc)
        return None


def get_river_discharge_batch(
    points: list[tuple[float, float]], past_days: int = 30, forecast_days: int = 7
) -> list[RiverDischarge | None] | None:
    """River flow for many points (GloFAS), in input order (None = service down)."""
    return _batched(
        points, _FLOOD_URL,
        lambda la, lo: {"latitude": la, "longitude": lo, "daily": "river_discharge",
                        "past_days": past_days, "forecast_days": forecast_days},
        _parse_river,
    )


@dataclass
class FireHotspots:
    """NASA FIRMS VIIRS (375 m) active-fire detections near a point."""

    detections: list[dict[str, Any]]
    days: int
    radius_km: float
    retrieved_at: str
    source: str = "NASA FIRMS VIIRS S-NPP NRT"


_FIRMS_URL = "https://firms.modaps.eosdis.nasa.gov/api/area/csv/{key}/VIIRS_SNPP_NRT/{bbox}/{days}"


def get_fire_hotspots_bbox(west: float, south: float, east: float, north: float, days: int = 2) -> list[dict[str, Any]] | None:
    """All FIRMS detections in a box (one request for the whole country). None = no key / unreachable."""
    import csv
    import io

    from agent.config.settings import agent_settings

    key = (agent_settings.FIRMS_MAP_KEY or "").strip()
    if not key:
        return None
    try:
        with httpx.Client(timeout=30.0) as client:
            resp = client.get(_FIRMS_URL.format(key=key, bbox=f"{west},{south},{east},{north}", days=max(1, min(days, 10))))
            resp.raise_for_status()
            text = resp.text
        if not text.lstrip().lower().startswith("latitude"):
            raise ValueError(text[:120])
        out = []
        for row in csv.DictReader(io.StringIO(text)):
            try:
                out.append({"lat": float(row["latitude"]), "lng": float(row["longitude"]), "date": row.get("acq_date"),
                            "time": row.get("acq_time"), "frp_mw": _num(row.get("frp")), "confidence": row.get("confidence")})
            except (KeyError, TypeError, ValueError):
                continue
        return out
    except Exception as exc:  # noqa: BLE001
        logger.warning("FIRMS country query failed: %s", exc)
        return None


def get_fire_hotspots(lat: float, lng: float, radius_km: float = 15.0, days: int = 2) -> FireHotspots | None:
    """Satellite fire detections within ``radius_km`` over the last ``days`` days.

    None when no FIRMS_MAP_KEY is configured or the service is unreachable
    (so "no data" is never read as "no fire"). Never raises.
    """
    import csv
    import io
    import math

    from agent.config.settings import agent_settings

    key = (agent_settings.FIRMS_MAP_KEY or "").strip()
    if not key:
        return None
    dlat = radius_km / 111.0
    dlng = radius_km / (111.0 * max(0.2, math.cos(math.radians(lat))))
    bbox = f"{lng - dlng:.4f},{lat - dlat:.4f},{lng + dlng:.4f},{lat + dlat:.4f}"
    try:
        with httpx.Client(timeout=_TIMEOUT_SECONDS) as client:
            resp = client.get(_FIRMS_URL.format(key=key, bbox=bbox, days=max(1, min(days, 10))))
            resp.raise_for_status()
            text = resp.text
        if not text.lstrip().lower().startswith("latitude"):
            raise ValueError(text[:120])
        out = []
        for row in csv.DictReader(io.StringIO(text)):
            try:
                plat, plng = float(row["latitude"]), float(row["longitude"])
            except (KeyError, TypeError, ValueError):
                continue
            d = 2 * 6371.0 * math.asin(math.sqrt(
                math.sin(math.radians(plat - lat) / 2) ** 2
                + math.cos(math.radians(lat)) * math.cos(math.radians(plat)) * math.sin(math.radians(plng - lng) / 2) ** 2
            ))
            if d <= radius_km:
                out.append({"lat": plat, "lng": plng, "km": round(d, 1), "date": row.get("acq_date"),
                            "time": row.get("acq_time"), "frp_mw": _num(row.get("frp")),
                            "confidence": row.get("confidence")})
        return FireHotspots(detections=out, days=days, radius_km=radius_km,
                            retrieved_at=datetime.now(UTC).isoformat())
    except Exception as exc:  # noqa: BLE001
        logger.warning("FIRMS fire detections unavailable for (%s, %s): %s", lat, lng, exc)
        return None


def get_pm25_series(lat: float, lng: float, days: int = 3) -> dict[str, Any] | None:
    """Hourly PM2.5 (CAMS) at one point, including the previous day: {"times", "pm2_5"}."""
    from agent.tools.weather.air_quality import get_pm25_forecasts

    res = get_pm25_forecasts([(lat, lng)], days=days)
    return res[0] if res else None


__all__ = [
    "DailyMaxTemperature",
    "get_daily_max_temperature_batch",
    "get_hourly_conditions_batch",
    "get_river_discharge_batch",
    "get_fire_hotspots_bbox",
    "FireHotspots",
    "get_fire_hotspots",
    "HourlyConditions",
    "RiverDischarge",
    "get_hourly_conditions",
    "get_river_discharge",
    "get_pm25_series",
]
