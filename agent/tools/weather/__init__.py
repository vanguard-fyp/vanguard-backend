"""Weather and hazard-observation tools (Open-Meteo)."""

from agent.tools.weather.get_forecast import (
    ForecastData,
    HourlyPrecipitation,
    get_forecast,
    get_hourly_precipitation,
)
from agent.tools.weather.hazard_data import (
    HourlyConditions,
    RiverDischarge,
    get_hourly_conditions,
    get_pm25_series,
    get_river_discharge,
)

__all__ = [
    "ForecastData",
    "HourlyConditions",
    "HourlyPrecipitation",
    "RiverDischarge",
    "get_forecast",
    "get_hourly_conditions",
    "get_hourly_precipitation",
    "get_pm25_series",
    "get_river_discharge",
]
