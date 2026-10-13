"""Open-Meteo air-quality forecast (CAMS) — hourly PM2.5 for haze early warning."""

from __future__ import annotations

from typing import Any

import httpx

from app.core.logger import logger

_AQ_URL = "https://air-quality-api.open-meteo.com/v1/air-quality"
_REQUEST_TIMEOUT_SECONDS = 15.0
_BATCH = 50  # locations per request

# US EPA PM2.5 AQI breakpoints (24-h mean, µg/m³), 2024 revision.
_PM25_BREAKPOINTS = [
    (0.0, 9.0, 0, 50),
    (9.1, 35.4, 51, 100),
    (35.5, 55.4, 101, 150),
    (55.5, 125.4, 151, 200),
    (125.5, 225.4, 201, 300),
    (225.5, 325.4, 301, 500),
]
AQI_CATEGORIES = [
    (50, "Good"),
    (100, "Moderate"),
    (150, "Unhealthy for sensitive groups"),
    (200, "Unhealthy"),
    (300, "Very unhealthy"),
    (500, "Hazardous"),
]


def pm25_to_aqi(pm25: float) -> int:
    """Convert a 24-h mean PM2.5 concentration to the US EPA AQI (capped at 500)."""
    c = max(0.0, round(float(pm25), 1))
    for c_lo, c_hi, i_lo, i_hi in _PM25_BREAKPOINTS:
        if c <= c_hi:
            return round((i_hi - i_lo) / (c_hi - c_lo) * (c - c_lo) + i_lo)
    return 500


def aqi_category(aqi: int) -> str:
    for upper, name in AQI_CATEGORIES:
        if aqi <= upper:
            return name
    return "Hazardous"


def get_pm25_forecasts(points: list[tuple[float, float]], days: int = 3) -> list[dict[str, Any] | None] | None:
    """Hourly PM2.5 forecast for each (lat, lng), in input order.

    Each item is ``{"times": [...], "pm2_5": [...]}`` (values may be None), or
    None for a location the API did not return. Returns None when the service is
    unreachable. Never raises.
    """
    out: list[dict[str, Any] | None] = []
    try:
        with httpx.Client(timeout=_REQUEST_TIMEOUT_SECONDS) as client:
            for i in range(0, len(points), _BATCH):
                chunk = points[i:i + _BATCH]
                resp = client.get(
                    _AQ_URL,
                    params={
                        "latitude": ",".join(f"{lat:.4f}" for lat, _ in chunk),
                        "longitude": ",".join(f"{lng:.4f}" for _, lng in chunk),
                        "hourly": "pm2_5",
                        "forecast_days": days,
                        "past_days": 1,  # so the trailing 24-h mean is complete from now
                        "timezone": "Asia/Kuala_Lumpur",
                    },
                )
                resp.raise_for_status()
                body = resp.json()
                items = body if isinstance(body, list) else [body]
                for j in range(len(chunk)):
                    item = items[j] if j < len(items) else None
                    hourly = (item or {}).get("hourly") or {}
                    out.append(
                        {"times": list(hourly.get("time") or []), "pm2_5": list(hourly.get("pm2_5") or [])}
                        if hourly.get("pm2_5") else None
                    )
    except Exception as exc:  # noqa: BLE001
        logger.warning("air quality forecast unavailable: %s", exc)
        return None
    return out


__all__ = ["get_pm25_forecasts", "pm25_to_aqi", "aqi_category"]
