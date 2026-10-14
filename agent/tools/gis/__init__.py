"""GIS tools: distance, routing, geocoding, shelters, accessibility.

Distance is pure Haversine; routing/geocoding are external integrations;
POI data access is delegated to map_poi_service (radius filter stays agent-side).
"""

from agent.tools.gis.types import AccessibilityResult, GeocodeResult, RouteData
from agent.tools.gis.distance import calculate_distance
from agent.tools.gis.routing import get_route
from agent.tools.gis.geocoding import geocode
from agent.tools.gis.shelters import get_nearby_shelters
from agent.tools.gis.places import get_places
from agent.tools.gis.accessibility import check_accessibility

__all__ = [
    "RouteData",
    "GeocodeResult",
    "AccessibilityResult",
    "calculate_distance",
    "get_route",
    "geocode",
    "get_nearby_shelters",
    "get_places",
    "check_accessibility",
]
