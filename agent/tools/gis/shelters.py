"""Nearby shelters/hospitals: POI data from map_poi_service + agent-only radius filter."""

from __future__ import annotations

from typing import Any

from app.services import map_poi_service
from agent.tools.gis.distance import calculate_distance

_SHELTER_CATEGORIES = ("Shelter", "Hospital")
_OPERATIONAL_STATUSES = ("Operational", "Near Capacity", "Active")


def get_nearby_shelters(
    lat: float, lng: float, radius_km: float, area: str | None = None
) -> list[dict[str, Any]]:
    """Return operational shelters/hospitals within ``radius_km`` of a point.

    POIs are read via map_poi_service (Shelter/Hospital + operational statuses);
    this tool applies the Haversine radius filter, augments each POI with
    ``distance_km``, and sorts nearest-first. An optional ``area`` substring
    filter matches the POI name. Returns [] on failure.
    """
    rows: list[dict[str, Any]] = map_poi_service.list_pois_by_category_status(
        list(_SHELTER_CATEGORIES), list(_OPERATIONAL_STATUSES)
    )

    area_needle = area.strip().lower() if area and area.strip() else None

    nearby: list[dict[str, Any]] = []
    for poi in rows:
        poi_lat = poi.get("lat")
        poi_lng = poi.get("lng")
        if poi_lat is None or poi_lng is None:
            continue

        if area_needle is not None:
            name = str(poi.get("name", "")).lower()
            if area_needle not in name:
                continue

        try:
            distance = calculate_distance(lat, lng, float(poi_lat), float(poi_lng))
        except (TypeError, ValueError):
            continue

        if distance <= radius_km:
            enriched = dict(poi)
            enriched["distance_km"] = distance
            nearby.append(enriched)

    nearby.sort(key=lambda p: p["distance_km"])
    return nearby


__all__ = ["get_nearby_shelters"]
