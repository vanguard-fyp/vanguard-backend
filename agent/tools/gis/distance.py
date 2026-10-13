"""Pure Haversine distance (agent-only, no external call)."""

from __future__ import annotations

import math

_EARTH_RADIUS_KM = 6371.0088


def calculate_distance(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Great-circle distance between two points in kilometres (Haversine).

    Pure and deterministic: non-negative, symmetric, and exactly 0.0 for
    identical points.
    """
    if lat1 == lat2 and lng1 == lng2:
        return 0.0

    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lambda = math.radians(lng2 - lng1)

    a = (
        math.sin(d_phi / 2.0) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2.0) ** 2
    )
    a = min(1.0, max(0.0, a))
    c = 2.0 * math.asin(math.sqrt(a))
    return abs(_EARTH_RADIUS_KM * c)


__all__ = ["calculate_distance"]
