"""Open-Meteo hourly forecast access (agent-only external integration)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import httpx

from app.core.logger import logger

_OPEN_METEO_URL = "https://api.open-meteo.com/v1/forecast"
_REQUEST_TIMEOUT_SECONDS = 10.0


@dataclass
class ForecastData:
    """Summarised weather forecast.

    max_precip_mm / max_wind_kmh are the single-hour peaks. max_precip_24h_mm is
    the peak rolling 24-hour rainfall accumulation across the window — the signal
    that matters for flood early warning.
    """

    max_precip_mm: float
    max_wind_kmh: float
    max_precip_24h_mm: float = 0.0
    raw: dict[str, Any] = field(default_factory=dict)


def _max_rolling_sum(values: list[float], window: int) -> float:
    """Peak sum over any contiguous ``window``-length slice of ``values``."""
    if not values:
        return 0.0
    w = min(window, len(values))
    current = sum(values[:w])
    best = current
    for i in range(w, len(values)):
        current += values[i] - values[i - w]
        if current > best:
            best = current
    return best


def get_forecast(lat: float, lng: float, hours: int = 72) -> ForecastData | None:
    """Fetch an Open-Meteo hourly forecast and reduce it to peak precip/wind.

    Returns a ForecastData summary, or None if the request fails or the payload
    cannot be parsed. Never raises to the caller.
    """
    params = {
        "latitude": lat,
        "longitude": lng,
        "hourly": "precipitation,rain,wind_speed_10m",
        "forecast_hours": hours,
    }

    try:
        with httpx.Client(timeout=_REQUEST_TIMEOUT_SECONDS) as client:
            response = client.get(_OPEN_METEO_URL, params=params)
            response.raise_for_status()
            payload = response.json()
    except Exception as exc:  # noqa: BLE001 - tool must never raise to callers
        logger.warning(f"Open-Meteo forecast request failed for ({lat}, {lng}): {exc}")
        return None

    try:
        hourly = payload.get("hourly", {}) if isinstance(payload, dict) else {}
        precip = hourly.get("precipitation") or []
        rain = hourly.get("rain") or []
        wind = hourly.get("wind_speed_10m") or []

        # Hourly precipitation series (prefer the combined 'precipitation'
        # field; fall back to 'rain' only when precipitation is absent).
        precip_series = [float(v) for v in precip if v is not None]
        if not precip_series:
            precip_series = [float(v) for v in rain if v is not None]
        wind_values = [float(v) for v in wind if v is not None]

        max_precip_mm = max(precip_series) if precip_series else 0.0
        max_wind_kmh = max(wind_values) if wind_values else 0.0
        max_precip_24h_mm = _max_rolling_sum(precip_series, 24)

        return ForecastData(
            max_precip_mm=max_precip_mm,
            max_wind_kmh=max_wind_kmh,
            max_precip_24h_mm=max_precip_24h_mm,
            raw=payload,
        )
    except Exception as exc:  # noqa: BLE001 - defensive against malformed payloads
        logger.warning(f"Could not parse Open-Meteo forecast payload for ({lat}, {lng}): {exc}")
        return None


__all__ = ["ForecastData", "get_forecast"]
# backward-compatible re-export of the helper for tests
__all__.append("_max_rolling_sum")


@dataclass
class HourlyPrecipitation:
    """Hourly precipitation series with provenance (Open-Meteo forecast model).

    ``times`` are ISO local timestamps returned by the API (timezone given in
    ``timezone``); ``precip_mm`` aligns index-for-index with ``times``. The
    first element is the current hour.
    """

    times: list[str]
    precip_mm: list[float]
    timezone: str
    retrieved_at: str
    source_url: str
    latitude: float
    longitude: float


def get_hourly_precipitation(
    lat: float, lng: float, hours: int = 72
) -> HourlyPrecipitation | None:
    """Fetch hourly precipitation for the next ``hours`` hours. None on failure.

    Unlike :func:`get_forecast` this keeps the full time series so horizons can
    be computed deterministically, and records provenance. Missing values in the
    series are dropped together with their timestamps (never zero-filled).
    """
    from datetime import UTC, datetime

    params = {
        "latitude": lat,
        "longitude": lng,
        "hourly": "precipitation",
        "forecast_hours": max(1, min(int(hours), 168)),
        "timezone": "Asia/Kuala_Lumpur",
    }
    try:
        with httpx.Client(timeout=_REQUEST_TIMEOUT_SECONDS) as client:
            response = client.get(_OPEN_METEO_URL, params=params)
            response.raise_for_status()
            payload = response.json()
    except Exception as exc:  # noqa: BLE001 - tool must never raise
        logger.warning(f"Open-Meteo hourly request failed for ({lat}, {lng}): {exc}")
        return None
    try:
        hourly = payload.get("hourly") or {}
        times_raw = hourly.get("time") or []
        values_raw = hourly.get("precipitation") or []
        times: list[str] = []
        values: list[float] = []
        for t, v in zip(times_raw, values_raw, strict=False):
            if v is None or t is None:
                continue
            fv = float(v)
            if fv < 0:
                continue
            times.append(str(t))
            values.append(fv)
        if not times:
            return None
        return HourlyPrecipitation(
            times=times,
            precip_mm=values,
            timezone=str(payload.get("timezone") or "Asia/Kuala_Lumpur"),
            retrieved_at=datetime.now(UTC).isoformat(),
            source_url=_OPEN_METEO_URL,
            latitude=float(payload.get("latitude", lat)),
            longitude=float(payload.get("longitude", lng)),
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning(f"Could not parse Open-Meteo hourly payload for ({lat}, {lng}): {exc}")
        return None


__all__ += ["HourlyPrecipitation", "get_hourly_precipitation"]
