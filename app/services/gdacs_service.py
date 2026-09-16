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
        return []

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

            lat = float(lat_str) if lat_str else 0.0
            lng = float(lng_str) if lng_str else 0.0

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
    if not force_refresh and _cached_global_events and (now - _last_fetch_time < CACHE_TTL_SECONDS):
        return _cached_global_events

    try:
        url = "https://www.gdacs.org/xml/rss.xml"
        with httpx.Client(timeout=8.0) as client:
            response = client.get(url)
            if response.status_code == 200 and response.text:
                parsed = _parse_xml_feed(response.text)
                if parsed:
                    _cached_global_events = parsed
                    _last_fetch_time = now
                    logger.info(f"Successfully fetched and parsed {len(parsed)} live GDACS global disasters.")
                    return _cached_global_events
    except Exception as exc:
        logger.warning(f"Could not reach external GDACS RSS feed ({exc}); using fallback global telemetry.")

    if not _cached_global_events:
        _cached_global_events = []
        _last_fetch_time = now

    return _cached_global_events
