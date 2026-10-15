"""Recent earthquakes near a point from the USGS FDSN event service (no key needed)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx

from app.core.logger import logger

_USGS_URL = "https://earthquake.usgs.gov/fdsnws/event/1/query"
_TIMEOUT_SECONDS = 15.0


@dataclass
class RecentQuakes:
    """Events within ``radius_km`` over the last ``days`` days, newest first."""

    events: list[dict[str, Any]]  # {mag, km, time (ISO UTC), place}
    radius_km: float
    days: int
    min_magnitude: float
    retrieved_at: str
    source: str = "USGS earthquake catalogue"


def get_recent_earthquakes(
    lat: float, lng: float, radius_km: float = 150.0, days: int = 7, min_magnitude: float = 2.5
) -> RecentQuakes | None:
    """None when the service is unreachable (so "no data" is never read as "no quakes")."""
    start = (datetime.now(UTC) - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%S")
    params = {
        "format": "geojson", "latitude": lat, "longitude": lng, "maxradiuskm": radius_km,
        "starttime": start, "minmagnitude": min_magnitude, "orderby": "time", "limit": 200,
    }
    try:
        with httpx.Client(timeout=_TIMEOUT_SECONDS) as client:
            resp = client.get(_USGS_URL, params=params)
            resp.raise_for_status()
            body = resp.json()
    except Exception as exc:  # noqa: BLE001 — tool must never raise
        logger.warning("USGS earthquake feed unavailable for (%s, %s): %s", lat, lng, exc)
        return None
    import math

    events = []
    for f in body.get("features") or []:
        try:
            props, (elng, elat, *_rest) = f["properties"], f["geometry"]["coordinates"]
            d = 2 * 6371.0 * math.asin(math.sqrt(
                math.sin(math.radians(elat - lat) / 2) ** 2
                + math.cos(math.radians(lat)) * math.cos(math.radians(elat)) * math.sin(math.radians(elng - lng) / 2) ** 2
            ))
            events.append({
                "mag": float(props["mag"]), "km": round(d, 1), "place": props.get("place"),
                "time": datetime.fromtimestamp(int(props["time"]) / 1000, UTC).isoformat(),
            })
        except (KeyError, TypeError, ValueError):
            continue
    return RecentQuakes(events=events, radius_km=radius_km, days=days, min_magnitude=min_magnitude,
                        retrieved_at=datetime.now(UTC).isoformat())


__all__ = ["RecentQuakes", "get_recent_earthquakes"]
