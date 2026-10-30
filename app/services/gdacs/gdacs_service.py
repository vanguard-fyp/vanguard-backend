"""
GDACS (Global Disaster Alert and Coordination System) Integration Service.
Provides live worldwide disaster telemetry with in-memory caching and resilient XML parsing.
"""

import time
import logging
import xml.etree.ElementTree as ET
from typing import Any, Dict, List, Optional
import httpx

logger = logging.getLogger("vanguard.gdacs")

# 5 minutes in-memory cache TTL
CACHE_TTL_SECONDS = 300
FETCH_TIMEOUT_SECONDS = 45.0  # ~750 KB feed; slow from some networks
FAILURE_RETRY_SECONDS = 60
_status: Dict[str, Any] = {"ok": None, "checked": 0.0, "fetched_at": None, "error": None}
_cached_global_events: List[Dict[str, Any]] = []
_last_fetch_time: float = 0.0

HAZARD_TYPE_NAMES: Dict[str, str] = {
    "EQ": "Earthquake",
    "TC": "Tropical Cyclone",
    "FL": "Flood",
    "VO": "Volcanic Eruption",
    "DR": "Drought",
    "WF": "Forest Fire / Wildfire",
    "TS": "Tsunami",
}

# Namespace map for GDACS RSS
NAMESPACES = {
    "gdacs": "http://www.gdacs.org",
    "geo": "http://www.w3.org/2003/01/geo/wgs84_pos#",
    "georss": "http://www.georss.org/georss",
}

def _parse_xml_feed(xml_text: str) -> List[Dict[str, Any]]:
    """Parse GDACS XML RSS payload into structured disaster events."""
    root = ET.fromstring(xml_text)
    channel = root.find("channel")
    if channel is None:
        raise ValueError("GDACS response is missing its RSS channel")

    events: List[Dict[str, Any]] = []

    for item in channel.findall("item"):
        try:
            title = item.findtext("title", "Global Disaster Alert").strip()
            description = item.findtext("description", "").strip()
            link = item.findtext("link", "https://www.gdacs.org").strip()
            guid = item.findtext("guid", "").strip()
            pub_date = item.findtext("pubDate", "").strip()

            # GDACS specific fields
            event_type = item.findtext("{http://www.gdacs.org}eventtype", "").strip()
            alert_level = item.findtext("{http://www.gdacs.org}alertlevel", "Green").strip().capitalize()
            country = item.findtext("{http://www.gdacs.org}country", "Global").strip()
            event_id = item.findtext("{http://www.gdacs.org}eventid", guid or "0").strip()
            severity_str = item.findtext("{http://www.gdacs.org}severity", "").strip()
            pop_str = item.findtext("{http://www.gdacs.org}population", "0").strip()

            # Coordinates
            lat_str = item.findtext("{http://www.w3.org/2003/01/geo/wgs84_pos#}lat")
            lng_str = item.findtext("{http://www.w3.org/2003/01/geo/wgs84_pos#}long")
            if not lat_str or not lng_str:
                point_str = item.findtext("{http://www.georss.org/georss}point", "")
                if point_str and " " in point_str:
                    lat_str, lng_str = point_str.split(" ", 1)

            if not lat_str or not lng_str:
                # No coordinates: cannot be mapped or matched to a district (never 0,0).
                continue
            lat = float(lat_str)
            lng = float(lng_str)

            try:
                pop = int(float(pop_str.replace(",", ""))) if pop_str else 0
            except ValueError:
                pop = 0

            hazard_name = HAZARD_TYPE_NAMES.get(event_type.upper(), event_type or "Disaster Hazard")

            events.append({
                "id": f"GDACS-{event_type.upper()}-{event_id}",
                "eventId": event_id,
                "title": title,
                "description": description,
                "hazardType": hazard_name,
                "hazardCode": event_type.upper() or "GEN",
                "alertLevel": alert_level,
                "country": country,
                "lat": lat,
                "lng": lng,
                "date": pub_date or time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                "severity": severity_str or f"{alert_level} Alert",
                "affectedPopulation": pop,
                "link": link,
                "isCurrent": True,
                "source": "GDACS Global",
            })
        except Exception as e:
            logger.debug(f"Skipping malformed GDACS item: {e}")
            continue

    return events


def get_live_global_disasters(force_refresh: bool = False) -> List[Dict[str, Any]]:
    """
    Fetch and return live GDACS global disaster hazards with 5-minute in-memory caching.
    """
    global _cached_global_events, _last_fetch_time

    now = time.time()
    if not force_refresh and _status["ok"] is True and (now - _last_fetch_time < CACHE_TTL_SECONDS):
        return _cached_global_events

    # A failed fetch is retried after a short pause (not the full cache TTL).
    if not force_refresh and _status["ok"] is False and now - _status["checked"] < FAILURE_RETRY_SECONDS:
        return _cached_global_events

    try:
        url = "https://www.gdacs.org/xml/rss.xml"
        # The feed is ~750 KB; 8 s was too short and silently returned nothing.
        with httpx.Client(timeout=FETCH_TIMEOUT_SECONDS, follow_redirects=True) as client:
            response = client.get(url)
            response.raise_for_status()
            parsed = _parse_xml_feed(response.text)
        _cached_global_events = parsed
        _last_fetch_time = now
        _status.update(ok=True, checked=now, fetched_at=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), error=None)
        logger.info(f"Fetched {len(parsed)} live GDACS events.")
        return _cached_global_events
    except Exception as exc:
        _status.update(ok=False, checked=now, error=str(exc)[:200])
        logger.warning(f"Could not reach the GDACS RSS feed ({exc}); keeping the last good list.")
    return _cached_global_events


def gdacs_status() -> Dict[str, Any]:
    """Whether the last GDACS fetch worked (so "no alerts" is not confused with "feed down")."""
    return {"available": _status["ok"] is True, "fetched_at": _status.get("fetched_at"), "error": _status.get("error")}
