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
from typing import Any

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
    source_url: str = _FORECAST_URL
    timezone: str = _TZ


def get_hourly_conditions(lat: float, lng: float, hours: int = 72) -> HourlyConditions | None:
    """Wind, gusts, humidity, temperature and rain for the next ``hours`` hours."""
    params = {
        "latitude": lat,
        "longitude": lng,
        "hourly": "wind_speed_10m,wind_gusts_10m,relative_humidity_2m,temperature_2m,precipitation",
        "forecast_hours": max(1, min(int(hours), 168)),
        "daily": "precipitation_sum",
        "past_days": 7,
        "forecast_days": 1,
        "timezone": _TZ,
    }
    try:
        with httpx.Client(timeout=_TIMEOUT_SECONDS) as client:
            resp = client.get(_FORECAST_URL, params=params)
            resp.raise_for_status()
            body = resp.json()
    except Exception as exc:  # noqa: BLE001 — tool must never raise
        logger.warning("hourly conditions unavailable for (%s, %s): %s", lat, lng, exc)
        return None
    try:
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
            past_7d_rain_mm=round(sum(past), 1) if past else None,
            retrieved_at=datetime.now(UTC).isoformat(),
        )
        return out if out.times else None
    except Exception as exc:  # noqa: BLE001
        logger.warning("could not parse hourly conditions for (%s, %s): %s", lat, lng, exc)
        return None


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
        daily = body.get("daily") or {}
        dates = [str(t) for t in daily.get("time") or []]
        values = [_num(v) for v in daily.get("river_discharge") or []]
        if not dates or all(v is None for v in values):
            return None
        today = _local_hour_key()[:10]
        idx = next((i for i, d in enumerate(dates) if d >= today), len(dates) - 1)
        return RiverDischarge(dates=dates, discharge_m3s=values, today_index=idx,
                              retrieved_at=datetime.now(UTC).isoformat())
    except Exception as exc:  # noqa: BLE001
        logger.warning("could not parse river discharge for (%s, %s): %s", lat, lng, exc)
        return None


def get_pm25_series(lat: float, lng: float, days: int = 3) -> dict[str, Any] | None:
    """Hourly PM2.5 (CAMS) at one point, including the previous day: {"times", "pm2_5"}."""
    from agent.tools.weather.air_quality import get_pm25_forecasts

    res = get_pm25_forecasts([(lat, lng)], days=days)
    return res[0] if res else None


__all__ = [
    "HourlyConditions",
    "RiverDischarge",
    "get_hourly_conditions",
    "get_river_discharge",
    "get_pm25_series",
]
