"""Weather and hazard-observation tools (Open-Meteo)."""

from agent.tools.weather.get_forecast import (
    ForecastData,
    HourlyPrecipitation,
    get_forecast,
    get_hourly_precipitation,
)
from agent.tools.weather.hazard_data import (
    FireHotspots,
    HourlyConditions,
    RiverDischarge,
    get_fire_hotspots,
    get_fire_hotspots_bbox,
    get_hourly_conditions,
    get_hourly_conditions_batch,
    get_pm25_series,
    get_river_discharge,
    get_river_discharge_batch,
)

__all__ = [
    "FireHotspots",
    "ForecastData",
    "get_fire_hotspots",
    "get_fire_hotspots_bbox",
    "get_hourly_conditions_batch",
    "get_river_discharge_batch",
    "HourlyConditions",
    "HourlyPrecipitation",
    "RiverDischarge",
    "get_forecast",
    "get_hourly_conditions",
    "get_hourly_precipitation",
    "get_pm25_series",
    "get_river_discharge",
]
