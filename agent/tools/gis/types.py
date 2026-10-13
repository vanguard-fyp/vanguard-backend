"""Typed result containers shared by the GIS tools."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class RouteData:
    """A driving route returned by the routing service."""

    distance_km: float
    duration_min: float
    points: list[list[float]]


@dataclass
class GeocodeResult:
    """A single geocoding match."""

    lat: float
    lng: float
    display_name: str


@dataclass
class AccessibilityResult:
    """Whether an incident is reachable by road from a team's location."""

    accessible: bool
    distance_km: float | None = None
    reason: str | None = None


__all__ = ["RouteData", "GeocodeResult", "AccessibilityResult"]
