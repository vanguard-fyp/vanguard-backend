"""Nominatim geocoding (agent-only external integration)."""

from __future__ import annotations

import httpx

from app.core.logger import logger
from agent.tools.gis.types import GeocodeResult

_NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
_USER_AGENT = "VanguardAgent/1.0 (disaster-response-coordination)"
_HTTP_TIMEOUT = 10.0


def geocode(query: str) -> GeocodeResult | None:
    """Geocode a free-text place query via Nominatim.

    Returns the top match, or None if the query is empty, the request fails, or
    no result is found. Never raises into the caller.
    """
    if not query or not query.strip():
        logger.warning("geocode: empty query")
        return None

    params = {"q": query.strip(), "format": "json", "limit": 1}
    headers = {"User-Agent": _USER_AGENT}

    try:
        resp = httpx.get(
            _NOMINATIM_URL, params=params, headers=headers, timeout=_HTTP_TIMEOUT
        )
        resp.raise_for_status()
        results = resp.json()
    except (httpx.HTTPError, ValueError) as exc:
        logger.warning("geocode: Nominatim request failed for %r: %s", query, exc)
        return None

    if not results:
        logger.info("geocode: no match for %r", query)
        return None

    top = results[0]
    try:
        return GeocodeResult(
            lat=float(top["lat"]),
            lng=float(top["lon"]),
            display_name=str(top.get("display_name", query)),
        )
    except (KeyError, TypeError, ValueError) as exc:
        logger.warning("geocode: malformed Nominatim payload for %r: %s", query, exc)
        return None


__all__ = ["geocode"]
