from typing import Any, Dict, List, Optional, cast
from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse

from app.models.analytics import (
    AgencyResponseTimeItem,
    AnalyticsSummaryResponse,
    DisasterTypeDistributionItem,
    MonthlyTrendItem,
    StateHeatmapItem,
)
from app.core.security import require_permission
from app.services import analytics_service

router = APIRouter(
    prefix="/analytics", tags=["Analytics & EOC Performance"], dependencies=[Depends(require_permission("VIEW_ALL"))]
)


@router.get("/summary")
def get_analytics_summary(year: str = "2026") -> Dict[str, Any]:
    """Retrieve aggregate summary KPIs, response time metrics, and trend percentages for executive reporting."""
    raw = analytics_service.get_analytics_summary(year=year)
    # Serialize with camelCase aliases so the frontend hooks can destructure directly.
    return AnalyticsSummaryResponse.model_validate(raw).model_dump(by_alias=True)



@router.get("/kpi-trends")
def get_kpi_trends() -> Dict[str, Any]:
    """Daily new-record series for the dashboard sparklines (7 days, with their dates)."""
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
def get_monthly_trends(year: str = "2026") -> List[MonthlyTrendItem]:
    """Retrieve historical monthly incident trend and resolution counts."""
    return analytics_service.get_monthly_trends(year=year)  # type: ignore[return-value]


@router.get("/disaster-types", response_model=List[DisasterTypeDistributionItem])
def get_disaster_type_distribution(year: Optional[str] = None) -> List[DisasterTypeDistributionItem]:
    """Incident count and share for every disaster type (optionally for one year)."""
    return analytics_service.get_disaster_type_distribution(year=year)  # type: ignore[return-value]


@router.get("/agency-response-times", response_model=List[AgencyResponseTimeItem])
def get_agency_response_times(year: Optional[str] = None) -> List[AgencyResponseTimeItem]:
    """Mean dispatch latency (incident occurred -> team first assigned) per agency."""
    return analytics_service.get_agency_response_times(year=year)  # type: ignore[return-value]


@router.get("/state-heatmap", response_model=List[StateHeatmapItem])
def get_state_heatmap(year: str = "2026") -> List[StateHeatmapItem]:
    """Retrieve state-by-state incident count and severity breakdown from Supabase."""
    return analytics_service.get_state_heatmap(year=year)  # type: ignore[return-value]



@router.get("/export/csv")
def export_analytics_csv(year: str = "2026") -> StreamingResponse:
    """
    Export all analytics data for the given year as a structured CSV download.
    Returns: StreamingResponse with Content-Disposition: attachment; filename=vanguard_analytics_{year}.csv
    """
    from app.services import export_service
    content = export_service.generate_csv(year)
    return StreamingResponse(
        content,
        media_type="text/csv",
        headers={"Content-Disposition": f"attachment; filename=vanguard_analytics_{year}.csv"},
    )


@router.get("/export/state-summary-csv")
def export_state_summary_csv(year: str = "2026") -> StreamingResponse:
    """
    Export State Disaster Impact & Performance Summary data as a formatted CSV download.
    """
    from app.services import export_service
    content = export_service.generate_state_summary_csv(year)
    return StreamingResponse(
        content,
        media_type="text/csv",
        headers={"Content-Disposition": f"attachment; filename=state_disaster_summary_{year}.csv"},
    )


@router.get("/export/excel")
def export_analytics_excel(year: str = "2026") -> StreamingResponse:
    """
    Export all analytics data for the given year as a multi-sheet formatted Excel workbook (.xlsx).
    Returns: StreamingResponse with Content-Disposition: attachment; filename=vanguard_analytics_{year}.xlsx
    """
    from app.services import export_service
    content = export_service.generate_excel(year)
    return StreamingResponse(
        content,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename=vanguard_analytics_{year}.xlsx"},
    )


@router.get("/export/national-sitrep")
def export_national_sitrep() -> StreamingResponse:
    """National situation report (PDF) as at now: active incidents, JKM relief centres
    by state and district (live), warnings in force and the response. Not stored."""
    from app.services import export_service
    from app.services.base import get_myr_now

    content = export_service.generate_national_sitrep_pdf()
    stamp = get_myr_now().strftime("%Y%m%d_%H%M")
    return StreamingResponse(
        content,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="SITREP_Nasional_{stamp}.pdf"'},
    )


@router.get("/export/pdf")
def export_analytics_pdf(year: str = "2026") -> StreamingResponse:
    """
    Generate and return a structured executive PDF report for the given year.
    Returns: StreamingResponse with Content-Disposition: attachment; filename=vanguard_report_{year}.pdf
    """
    from app.services import export_service
    content = export_service.generate_pdf(year)
    return StreamingResponse(
        content,
        media_type="application/pdf",
        headers={"Content-Disposition": f"attachment; filename=vanguard_report_{year}.pdf"},
    )

