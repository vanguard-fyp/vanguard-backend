from typing import Any, Dict, List, cast
from fastapi import APIRouter

from app.models.analytics import (
    AgencyResponseTimeItem,
    DisasterTypeDistributionItem,
    MonthlyTrendItem,
    StateHeatmapItem,
)
from app.services import analytics_service

router = APIRouter(prefix="/analytics", tags=["Analytics & EOC Performance"])


@router.get("/kpi-trends")
def get_kpi_trends() -> Dict[str, List[int]]:
    """Retrieve rolling KPI sparkline trend data computed from current database state."""
    return analytics_service.get_kpi_trends()


@router.get("/activity-feed")
def get_activity_feed() -> List[Dict[str, Any]]:
    """Retrieve chronological EOC activity timeline synthesized from recent incidents, missions, announcements, and requests."""
    return analytics_service.get_activity_feed()


@router.get("/severity-distribution")
def get_severity_distribution() -> List[Dict[str, Any]]:
    """Retrieve current disaster breakdown by severity category computed directly from Supabase incidents."""
    return analytics_service.get_severity_distribution()


@router.get("/response-trends")
def get_response_trends() -> List[Dict[str, Any]]:
    """Retrieve average response latency hourly trend."""
    return analytics_service.get_response_trends()


@router.get("/team-capacity")
def get_team_capacity() -> List[Dict[str, Any]]:
    """Retrieve squad deployment capacity metrics across agencies from Supabase rescue_teams."""
    return analytics_service.get_team_capacity()


@router.get("/resource-utilization")
def get_resource_utilization() -> List[Dict[str, Any]]:
    """Retrieve overall emergency asset utilization percentages based on inventory levels."""
    return analytics_service.get_resource_utilization()


@router.get("/network-graph")
def get_network_graph() -> Dict[str, Any]:
    """Dynamically build the EOC command network topology graph (nodes & edges) from Supabase tables."""
    return analytics_service.get_network_graph()


@router.get("/monthly-trends", response_model=List[MonthlyTrendItem])
def get_monthly_trends() -> List[Dict[str, Any]]:
    """Retrieve historical monthly incident trend and resolution counts."""
    return analytics_service.get_monthly_trends()


@router.get("/disaster-types", response_model=List[DisasterTypeDistributionItem])
def get_disaster_type_distribution() -> List[Dict[str, Any]]:
    """Retrieve disaster type breakdown distribution computed from Supabase incidents."""
    return analytics_service.get_disaster_type_distribution()


@router.get("/agency-response-times", response_model=List[AgencyResponseTimeItem])
def get_agency_response_times() -> List[Dict[str, Any]]:
    """Retrieve average response latency metrics per responding agency."""
    return analytics_service.get_agency_response_times()


@router.get("/state-heatmap", response_model=List[StateHeatmapItem])
def get_state_heatmap() -> List[Dict[str, Any]]:
    """Retrieve state-by-state incident count and severity breakdown from Supabase."""
    return analytics_service.get_state_heatmap()
