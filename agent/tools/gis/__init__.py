"""GIS tools: distance, routing, geocoding, shelters, accessibility.

Distance is pure Haversine; routing/geocoding are external integrations;
Shelters and hospitals come from live place providers (places.get_places).
"""

from agent.tools.gis.types import AccessibilityResult, GeocodeResult, RouteData
from agent.tools.gis.distance import calculate_distance
from agent.tools.gis.routing import get_route
from agent.tools.gis.geocoding import geocode
from agent.tools.gis.places import get_places, search_text
from agent.tools.gis.accessibility import check_accessibility

__all__ = [
    "RouteData",
    "GeocodeResult",
    "AccessibilityResult",
    "calculate_distance",
    "get_route",
    "geocode",
    "get_places",
    "search_text",
    "check_accessibility",
]
