"""
export_service.py — Vanguard Analytics Export
Generates CSV and PDF executive reports from live Supabase data.
- CSV: Python stdlib csv module → streaming generator
- PDF: reportlab for structured, styled report generation
"""
import csv
import io
from datetime import datetime, timezone
from typing import IO, Any, Dict, Generator, List

from fastapi import HTTPException

try:
    from reportlab.lib import colors
    from reportlab.lib.colors import HexColor
except ImportError:
    colors = None  # type: ignore
    HexColor = None  # type: ignore

from app.services.analytics import analytics_service
from app.core.logger import logger


# ─── Helpers ──────────────────────────────────────────────────────────────────

def _na(value: Any, suffix: str = "") -> str:
    """Display a possibly-missing figure; missing data is shown as "n/a", never estimated."""
    return "n/a" if value is None else f"{value}{suffix}"


def _fetch_all_analytics(year: str) -> Dict[str, Any]:
    """Gather all analytics data needed for export in one place."""
    try:
        return {
            "summary": analytics_service.get_analytics_summary(year=year),
            "monthly_trends": analytics_service.get_monthly_trends(year=year),
            "disaster_types": analytics_service.get_disaster_type_distribution(year=year),
            "agency_response": analytics_service.get_agency_response_times(year=year),
            "severity_dist": analytics_service.get_severity_distribution(),
            "resource_util": analytics_service.get_resource_utilization(),
            "state_heatmap": analytics_service.get_state_heatmap(year=year),
            "team_capacity": analytics_service.get_team_capacity(),
        }
    except Exception as e:
        logger.error(f"Export data fetch error: {e}")
        raise HTTPException(status_code=500, detail=f"Failed to gather analytics: {e}")


# ─── CSV Export ───────────────────────────────────────────────────────────────

def generate_csv(year: str) -> Generator[str, None, None]:
    """
    Generate a multi-section CSV analytics export as a streaming generator.
    Sections separated by blank lines and section headers.
    """
    data = _fetch_all_analytics(year)
    output = io.StringIO()
    writer = csv.writer(output)

    def flush() -> str:
        val = output.getvalue()
        output.truncate(0)
        output.seek(0)
        return val

    writer.writerow(["Vanguard EDMS — Analytics Export Report"])
    writer.writerow([f"Year: {year}"])
    writer.writerow([f"Generated: {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}"])
    writer.writerow([])
    yield flush()

    writer.writerow(["=== 1. Monthly Incident Trends ==="])
    writer.writerow(["Month", "Total Incidents", "Resolved", "Resolution Rate (%)"])
    for row in data["monthly_trends"]:
        incidents = row.get("incidents", 0)
        resolved = row.get("resolved", 0)
        rate = round((resolved / incidents) * 100, 1) if incidents > 0 else 0.0
        writer.writerow([row["month"], incidents, resolved, rate])
    writer.writerow([])
    yield flush()

    writer.writerow(["=== 2. Disaster Type Distribution ==="])
    writer.writerow(["Type", "Incident Count"])
    for row in data["disaster_types"]:
        writer.writerow([row.get("name", ""), row.get("value", 0)])
    writer.writerow([])
    yield flush()

    writer.writerow(["=== 3. Agency Response Times ==="])
    writer.writerow(["Agency", "Average Response Time (mins)"])
    for row in data["agency_response"]:
        writer.writerow([row.get("agency", ""), _na(row.get("avg_mins"))])
    writer.writerow([])
    yield flush()

    writer.writerow(["=== 4. Severity Distribution ==="])
    writer.writerow(["Severity Level", "Count"])
    for row in data["severity_dist"]:
        writer.writerow([row.get("name", ""), row.get("value", 0)])
    writer.writerow([])
    yield flush()

    writer.writerow(["=== 5. Resource Utilization ==="])
    writer.writerow(["Category", "Utilization (%)"])
    for row in data["resource_util"]:
        writer.writerow([row.get("name", ""), row.get("value", 0)])
    writer.writerow([])
    yield flush()

    writer.writerow(["=== 6. Incident Count by State ==="])
    writer.writerow(["State", "Incident Count", "Peak Severity"])
    for row in data["state_heatmap"]:
        writer.writerow([row.get("state", ""), row.get("count", 0), row.get("severity") or "-"])
    writer.writerow([])
    yield flush()

    writer.writerow(["=== 7. Team Deployment Capacity ==="])
    writer.writerow(["Agency", "Deployed Personnel", "Available Personnel"])
    for row in data["team_capacity"]:
        writer.writerow([row.get("name", ""), row.get("deployed", 0), row.get("available", 0)])
    yield flush()


# ─── Excel Export ─────────────────────────────────────────────────────────────

def generate_excel(year: str) -> IO[bytes]:
    """
    Generate a formatted multi-sheet Excel executive analytics report using openpyxl.
    Sheets:
    1. Executive Summary & Monthly Trends
    2. Disaster & Severity Analysis
    3. Agency & Team Performance
    4. State Impact & Heatmap
    5. Resource Utilization
    """
    try:
        import openpyxl
        from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
        from openpyxl.utils import get_column_letter
    except ImportError:
        raise HTTPException(status_code=500, detail="openpyxl not installed. Run: uv add openpyxl")

    data = _fetch_all_analytics(year)
    wb = openpyxl.Workbook()

    # Styling definitions
    header_fill = PatternFill(start_color="1E3A8A", end_color="1E3A8A", fill_type="solid")
    header_font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
    title_font = Font(name="Calibri", size=14, bold=True, color="0F172A")
    subtitle_font = Font(name="Calibri", size=10, italic=True, color="64748B")
    data_font = Font(name="Calibri", size=10, color="1E293B")
    bold_data_font = Font(name="Calibri", size=10, bold=True, color="0F172A")
    zebra_fill = PatternFill(start_color="F8FAFC", end_color="F8FAFC", fill_type="solid")
    white_fill = PatternFill(start_color="FFFFFF", end_color="FFFFFF", fill_type="solid")

    thin_border = Border(
        left=Side(style="thin", color="E2E8F0"),
        right=Side(style="thin", color="E2E8F0"),
        top=Side(style="thin", color="E2E8F0"),
        bottom=Side(style="thin", color="E2E8F0"),
    )

    center_align = Alignment(horizontal="center", vertical="center")
    left_align = Alignment(horizontal="left", vertical="center")

    def auto_fit_columns(ws: Any) -> None:
        for col in ws.columns:
            max_len = 0
            col_letter = get_column_letter(col[0].column)
            for cell in col:
                val = str(cell.value or "")
                if cell.number_format and "%" in cell.number_format:
                    val += " %"
                max_len = max(max_len, len(val))
            ws.column_dimensions[col_letter].width = max(max_len + 4, 12)
            

    # ─────────────────────────────────────────────────────────────
    # Sheet 1: Monthly Trends
    # ─────────────────────────────────────────────────────────────
    ws1 = wb.active
    if ws1 is not None:
        ws1.title = "Monthly Trends"
    else:
        ws1 = wb.create_sheet(title="Monthly Trends")
    ws1.sheet_view.showGridLines = True

    ws1.cell(row=1, column=1, value=f"Vanguard EDMS — Monthly Incident & Resolution Trends ({year})").font = title_font
    ws1.cell(row=2, column=1, value=f"Generated: {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')} | Confidential").font = subtitle_font

    headers_1 = ["Month", "Total Incidents", "Resolved Incidents", "Resolution Rate (%)"]
    for col_idx, h in enumerate(headers_1, start=1):
        c = ws1.cell(row=4, column=col_idx, value=h)
        c.fill = header_fill
        c.font = header_font
        c.alignment = center_align
        c.border = thin_border

    row_num = 5
    for r_data in data["monthly_trends"]:
        incidents = r_data.get("incidents", 0)
        resolved = r_data.get("resolved", 0)
        rate = round((resolved / incidents) * 100, 1) if incidents > 0 else 0.0

        vals = [r_data.get("month", ""), incidents, resolved, rate]
        fill = zebra_fill if row_num % 2 == 0 else white_fill

        for col_idx, val in enumerate(vals, start=1):
            c = ws1.cell(row=row_num, column=col_idx, value=val)
            c.font = data_font
            c.fill = fill
            c.border = thin_border
            c.alignment = center_align if col_idx > 1 else left_align
        row_num += 1

    auto_fit_columns(ws1)

    # ─────────────────────────────────────────────────────────────
    # Sheet 2: Disaster & Severity Analysis
    # ─────────────────────────────────────────────────────────────
    ws2 = wb.create_sheet(title="Disaster & Severity")
    ws2.sheet_view.showGridLines = True

    ws2.cell(row=1, column=1, value=f"Vanguard EDMS — Disaster Type & Severity Distribution ({year})").font = title_font

    ws2.cell(row=3, column=1, value="Disaster Type Distribution").font = bold_data_font
    headers_2a = ["Disaster Type", "Incident Count", "Proportion (%)"]
    for col_idx, h in enumerate(headers_2a, start=1):
        c = ws2.cell(row=4, column=col_idx, value=h)
        c.fill = header_fill
        c.font = header_font
        c.alignment = center_align
        c.border = thin_border

    total_disaster_val = sum(r.get("value", 0) for r in data["disaster_types"]) or 1
    row_num = 5
    for r_data in data["disaster_types"]:
        val = r_data.get("value", 0)
        prop = round((val / total_disaster_val) * 100, 1)
        fill = zebra_fill if row_num % 2 == 0 else white_fill
        for col_idx, v in enumerate([r_data.get("name", ""), val, prop], start=1):
            c = ws2.cell(row=row_num, column=col_idx, value=v)
            c.font = data_font
            c.fill = fill
            c.border = thin_border
            c.alignment = left_align if col_idx == 1 else center_align
        row_num += 1

    # Severity distribution
    row_num += 2
    ws2.cell(row=row_num, column=1, value="Active Severity Breakdown").font = bold_data_font
    row_num += 1
    headers_2b = ["Severity Level", "Active Incidents"]
    for col_idx, h in enumerate(headers_2b, start=1):
        c = ws2.cell(row=row_num, column=col_idx, value=h)
        c.fill = header_fill
        c.font = header_font
        c.alignment = center_align
        c.border = thin_border

    row_num += 1
    for r_data in data["severity_dist"]:
        fill = zebra_fill if row_num % 2 == 0 else white_fill
        for col_idx, v in enumerate([r_data.get("name", ""), r_data.get("value", 0)], start=1):
            c = ws2.cell(row=row_num, column=col_idx, value=v)
            c.font = data_font
            c.fill = fill
            c.border = thin_border
            c.alignment = left_align if col_idx == 1 else center_align
        row_num += 1

    auto_fit_columns(ws2)

    # ─────────────────────────────────────────────────────────────
    # Sheet 3: Agency & Team Performance
    # ─────────────────────────────────────────────────────────────
    ws3 = wb.create_sheet(title="Agency & Teams")
    ws3.sheet_view.showGridLines = True

    ws3.cell(row=1, column=1, value=f"Vanguard EDMS — Agency Response & Squad Deployment ({year})").font = title_font

    ws3.cell(row=3, column=1, value="Agency Response Times").font = bold_data_font
    headers_3a = ["Agency", "Average Response Time (Minutes)"]
    for col_idx, h in enumerate(headers_3a, start=1):
        c = ws3.cell(row=4, column=col_idx, value=h)
        c.fill = header_fill
        c.font = header_font
        c.alignment = center_align
        c.border = thin_border

    row_num = 5
    for r_data in data["agency_response"]:
        fill = zebra_fill if row_num % 2 == 0 else white_fill
        for col_idx, v in enumerate([r_data.get("agency", ""), _na(r_data.get("avg_mins"))], start=1):
            c = ws3.cell(row=row_num, column=col_idx, value=v)
            c.font = data_font
            c.fill = fill
            c.border = thin_border
            c.alignment = left_align if col_idx == 1 else center_align
        row_num += 1

    row_num += 2
    ws3.cell(row=row_num, column=1, value="Team Capacity & Deployment").font = bold_data_font
    row_num += 1
    headers_3b = ["Agency", "Deployed Personnel", "Available Personnel", "Total Personnel"]
    for col_idx, h in enumerate(headers_3b, start=1):
        c = ws3.cell(row=row_num, column=col_idx, value=h)
        c.fill = header_fill
        c.font = header_font
        c.alignment = center_align
        c.border = thin_border

    row_num += 1
    for r_data in data["team_capacity"]:
        dep = r_data.get("deployed", 0)
        avail = r_data.get("available", 0)
        tot = dep + avail
        fill = zebra_fill if row_num % 2 == 0 else white_fill
        for col_idx, v in enumerate([r_data.get("name", ""), dep, avail, tot], start=1):
            c = ws3.cell(row=row_num, column=col_idx, value=v)
            c.font = data_font
            c.fill = fill
            c.border = thin_border
            c.alignment = left_align if col_idx == 1 else center_align
        row_num += 1

    auto_fit_columns(ws3)

    # ─────────────────────────────────────────────────────────────
    # Sheet 4: State Heatmap Summary
    # ─────────────────────────────────────────────────────────────
    ws4 = wb.create_sheet(title="State Summary")
    ws4.sheet_view.showGridLines = True

    ws4.cell(row=1, column=1, value=f"Vanguard EDMS — State Disaster Impact & Response Performance ({year})").font = title_font

    headers_4 = ["State", "Total Incidents", "Peak Severity", "Response Rate (%)", "Avg Resolution (hrs)", "Estimated Affected Population"]
    for col_idx, h in enumerate(headers_4, start=1):
        c = ws4.cell(row=4, column=col_idx, value=h)
        c.fill = header_fill
        c.font = header_font
        c.alignment = center_align
        c.border = thin_border

    row_num = 5
    for item in data["state_heatmap"]:
        state_name = item.get("state", "")
        count = item.get("count", 0)
        sev = item.get("severity") or "-"
        resp_rate = _na(item.get("resolved_pct"), "%")
        avg_res = _na(item.get("avg_resolution_hours"))
        pop = item.get("affected_population", 0)

        fill = zebra_fill if row_num % 2 == 0 else white_fill
        vals = [state_name, count, sev, resp_rate, avg_res, pop]
        for col_idx, val in enumerate(vals, start=1):
            c = ws4.cell(row=row_num, column=col_idx, value=val)
            c.font = data_font
            c.fill = fill
            c.border = thin_border
            c.alignment = left_align if col_idx == 1 else center_align
        row_num += 1

    auto_fit_columns(ws4)

    # ─────────────────────────────────────────────────────────────
    # Sheet 5: Resource Utilization
    # ─────────────────────────────────────────────────────────────
    ws5 = wb.create_sheet(title="Resource Utilization")
    ws5.sheet_view.showGridLines = True

    ws5.cell(row=1, column=1, value=f"Vanguard EDMS — Emergency Resource Inventory Utilization ({year})").font = title_font

    headers_5 = ["Category / Asset", "Utilization Rate (%)"]
    for col_idx, h in enumerate(headers_5, start=1):
        c = ws5.cell(row=4, column=col_idx, value=h)
        c.fill = header_fill
        c.font = header_font
        c.alignment = center_align
        c.border = thin_border

    row_num = 5
    for r_data in data["resource_util"]:
        fill = zebra_fill if row_num % 2 == 0 else white_fill
        for col_idx, v in enumerate([r_data.get("name", ""), r_data.get("value", 0)], start=1):
            c = ws5.cell(row=row_num, column=col_idx, value=v)
            c.font = data_font
            c.fill = fill
            c.border = thin_border
            c.alignment = left_align if col_idx == 1 else center_align
        row_num += 1

    auto_fit_columns(ws5)

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf


def _build_monthly_trends_drawing(trends: List[Dict[str, Any]]) -> Any:
    """Generate a vector bar chart drawing for monthly incident trends."""
    from reportlab.graphics.shapes import Drawing
    from reportlab.graphics.charts.barcharts import VerticalBarChart
    from reportlab.graphics.charts.legends import Legend
    from reportlab.lib import colors

    d = Drawing(470, 130)
    bc = VerticalBarChart()
    bc.x = 35
    bc.y = 20
    bc.height = 80
    bc.width = 420
    
    months: List[str] = []
    inc_data: List[float] = []
    res_data: List[float] = []
    for t in (trends or []):
        months.append(str(t.get("month") or "")[:3] or "Mon")
        try:
            inc_data.append(float(t.get("incidents") or 0))
        except (ValueError, TypeError):
            inc_data.append(0.0)
        try:
            res_data.append(float(t.get("resolved") or 0))
        except (ValueError, TypeError):
            res_data.append(0.0)

    if not months:
        months = ["Jan", "Feb", "Mar"]
        inc_data = [0.0, 0.0, 0.0]
        res_data = [0.0, 0.0, 0.0]

    max_val = max(max(inc_data + [10.0]), max(res_data + [10.0]))
    
    bc.data = [inc_data, res_data]
    bc.categoryAxis.categoryNames = months
    bc.categoryAxis.labels.fontSize = 7.5
    bc.categoryAxis.labels.dy = -10
    bc.valueAxis.valueMin = 0
    bc.valueAxis.valueMax = (int(max_val) // 10 + 1) * 10
    bc.valueAxis.valueStep = max(5, bc.valueAxis.valueMax // 4)
    bc.valueAxis.labels.fontSize = 7
    bc.bars[0].fillColor = colors.HexColor("#2563eb")
    bc.bars[1].fillColor = colors.HexColor("#10b981")
    d.add(bc)

    leg = Legend()
    leg.x = 280
    leg.y = 122
    leg.dx = 6
    leg.dy = 6
    leg.fontName = "Helvetica-Bold"
    leg.fontSize = 7
    leg.boxAnchor = "nw"
    leg.columnMaximum = 1
    leg.colorNamePairs = [
        (colors.HexColor("#2563eb"), "Incidents Reported"),
        (colors.HexColor("#10b981"), "Resolved Incidents"),
    ]
    d.add(leg)
    return d


def _build_disaster_pie_drawing(types_data: List[Dict[str, Any]]) -> Any:
    """Generate a vector pie chart drawing for disaster type distribution."""
    from reportlab.graphics.shapes import Drawing
    from reportlab.graphics.charts.piecharts import Pie
    from reportlab.graphics.charts.legends import Legend
    from reportlab.lib import colors

    d = Drawing(470, 135)
    pc = Pie()
    pc.x = 45
    pc.y = 20
    pc.width = 95
    pc.height = 95
    
    values: List[float] = []
    labels: List[str] = []
    for t in (types_data or []):
        try:
            val = float(t.get("value") if t.get("value") is not None else t.get("count", 0))
            values.append(max(0.1, val))
        except (ValueError, TypeError):
            values.append(0.1)
        labels.append(str(t.get("name") or "Type"))

    if not values:
        values = [1.0]
        labels = ["General"]

    total = sum(values) or 1.0
    pc.data = values
    pc.labels = [f"{round(v/total*100)}%" for v in values]
    pc.simpleLabels = 0
    
    palette = [
        colors.HexColor("#2563eb"), colors.HexColor("#f59e0b"),
        colors.HexColor("#ef4444"), colors.HexColor("#10b981"),
        colors.HexColor("#8b5cf6"), colors.HexColor("#06b6d4"),
    ]
    for i in range(len(values)):
        pc.slices[i].fillColor = palette[i % len(palette)]
        pc.slices[i].strokeWidth = 0.5
        pc.slices[i].strokeColor = colors.white
    d.add(pc)

    leg = Legend()
    leg.x = 185
    leg.y = 115
    leg.dx = 7
    leg.dy = 7
    leg.fontName = "Helvetica"
    leg.fontSize = 8.5
    leg.boxAnchor = "nw"
    leg.columnMaximum = 3
    leg.colorNamePairs = [
        (palette[i % len(palette)], f"{labels[i]}: {int(values[i])} ({round(values[i]/total*100)}%)")
        for i in range(len(labels))
    ]
    d.add(leg)
    return d


def _build_agency_response_drawing(agency_data: List[Dict[str, Any]]) -> Any:
    """Generate a vector bar chart drawing for agency response times."""
    from reportlab.graphics.shapes import Drawing
    from reportlab.graphics.charts.barcharts import VerticalBarChart
    from reportlab.lib import colors

    d = Drawing(470, 105)
    bc = VerticalBarChart()
    bc.x = 35
    bc.y = 20
    bc.height = 70
    bc.width = 420
    
    agencies: List[str] = []
    mins: List[float] = []
    for a in (agency_data or []):
        agencies.append(str(a.get("agency") or "Agency"))
        raw_m = a.get("avg_mins") if a.get("avg_mins") is not None else a.get("avgMins", 0)
        try:
            mins.append(float(raw_m or 0))
        except (ValueError, TypeError):
            mins.append(0.0)

    if not agencies:
        agencies = ["SMART", "BOMBA", "APM"]
        mins = [0.0, 0.0, 0.0]

    bc.data = [mins]
    bc.categoryAxis.categoryNames = agencies
    bc.categoryAxis.labels.fontSize = 8
    bc.categoryAxis.labels.dy = -10
    max_m = max(mins + [30.0])
    bc.valueAxis.valueMin = 0
    bc.valueAxis.valueMax = (int(max_m) // 10 + 1) * 10
    bc.valueAxis.valueStep = max(5, bc.valueAxis.valueMax // 4)
    bc.valueAxis.labels.fontSize = 7
    bc.bars[0].fillColor = colors.HexColor("#2563eb")
    d.add(bc)
    return d


def _build_resource_util_drawing(res_data: List[Dict[str, Any]]) -> Any:
    """Generate visual progress gauge bars for resource category utilization."""
    from reportlab.graphics.shapes import Drawing, Rect, String
    from reportlab.lib import colors

    d = Drawing(470, 85)
    y_start = 68
    for idx, item in enumerate((res_data or [])[:4]):
        name = str(item.get("name") or item.get("category") or "Resource")
        raw_val = item.get("value") if item.get("value") is not None else item.get("used", 0)
        try:
            val = min(100, max(0, int(float(raw_val or 0))))
        except (ValueError, TypeError):
            val = 0
        y = y_start - (idx * 20)
        
        d.add(String(10, y + 2, f"{name[:24]}", fontName="Helvetica-Bold", fontSize=8, fillColor=colors.HexColor("#334155")))
        # Background bar track
        bg_bar = Rect(160, y, 240, 9, rx=3, ry=3)
        bg_bar.fillColor = colors.HexColor("#f1f5f9")
        bg_bar.strokeColor = colors.HexColor("#cbd5e1")
        bg_bar.strokeWidth = 0.5
        d.add(bg_bar)

        # Fill bar
        bar_color = colors.HexColor("#ef4444") if val > 80 else colors.HexColor("#f59e0b") if val > 50 else colors.HexColor("#10b981")
        fill_w = max(4, int(240 * (val / 100)))
        fill_bar = Rect(160, y, fill_w, 9, rx=3, ry=3)
        fill_bar.fillColor = bar_color
        fill_bar.strokeColor = colors.transparent
        fill_bar.strokeWidth = 0
        d.add(fill_bar)
        d.add(String(410, y + 2, f"{val}%", fontName="Helvetica-Bold", fontSize=8, fillColor=colors.HexColor("#0f172a")))
    return d


def generate_pdf(year: str) -> IO[bytes]:
    """
    Generate a structured executive PDF report with graphical charts and tables using ReportLab.
    Returns an in-memory BytesIO ready for StreamingResponse.
    """
    try:
        from reportlab.lib import colors
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
        from reportlab.lib.units import cm
        from reportlab.platypus import (
            SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle,
            HRFlowable, PageBreak,
        )
    except ImportError:
        raise HTTPException(status_code=500, detail="reportlab not installed. Run: uv add reportlab")

    data = _fetch_all_analytics(year)
    buf = io.BytesIO()

    doc = SimpleDocTemplate(
        buf, pagesize=A4,
        rightMargin=1.8 * cm, leftMargin=1.8 * cm,
        topMargin=2.0 * cm, bottomMargin=1.8 * cm,
        title=f"Vanguard EDMS Executive Report {year}",
    )
    styles = getSampleStyleSheet()

    title_style = ParagraphStyle("VTitle", parent=styles["Title"], fontSize=20,
                                  textColor=colors.HexColor("#0f172a"), spaceAfter=4)
    subtitle_style = ParagraphStyle("VSubtitle", parent=styles["Normal"], fontSize=10.5,
                                     textColor=colors.HexColor("#64748b"), spaceAfter=14)
    section_style = ParagraphStyle("VSection", parent=styles["Heading2"], fontSize=12,
                                    textColor=colors.HexColor("#1e40af"), spaceBefore=14, spaceAfter=6)
    footer_style = ParagraphStyle("VFooter", parent=styles["Normal"], fontSize=7.5, textColor=colors.grey)

    HEADER_BG = colors.HexColor("#1e40af")
    ROW_EVEN = colors.HexColor("#f1f5f9")

    def make_table(headers: List[str], rows: List[List[Any]], col_widths: List[float]) -> Table:
        t = Table([headers] + rows, colWidths=[w * cm for w in col_widths])
        t.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), HEADER_BG),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
            ("FONTSIZE", (0, 0), (-1, -1), 8.5),
            ("ALIGN", (0, 0), (-1, -1), "LEFT"),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("ROWBACKGROUND", (0, 1), (-1, -1), [ROW_EVEN, colors.white]),
            ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#e2e8f0")),
            ("TOPPADDING", (0, 0), (-1, -1), 4),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ]))
        return t

    elements: List[Any] = []
    gen_ts = datetime.now(timezone.utc).strftime("%d %B %Y, %H:%M UTC")

    elements.append(Paragraph("VANGUARD EDMS", title_style))
    elements.append(Paragraph(f"Executive Disaster Intelligence & Response Analytics Report — {year}", subtitle_style))
    elements.append(Paragraph(f"Generated: {gen_ts} | Classification: RESTRICTED | NADMA EOC Command", styles["Normal"]))
    elements.append(HRFlowable(width="100%", thickness=1.5, color=colors.HexColor("#1e40af"), spaceAfter=10))

    # ── Executive KPI Summary Highlights ──
    summary = data.get("summary") or {}
    kpi_tot_inc = summary.get("total_incidents", sum(m.get("incidents", 0) for m in data["monthly_trends"]))
    kpi_evac = summary.get("total_affected_reported", 0)
    kpi_res_rate = _na(summary.get("resolution_rate"), "%")
    kpi_resp_time = _na(summary.get("avg_response_time_min"), " min")

    kpi_data = [
        [
            Paragraph("<font size=7 color='#64748b'><b>TOTAL INCIDENTS</b></font><br/><font size=14 color='#0f172a'><b>" + str(kpi_tot_inc) + "</b></font><br/><font size=6.5 color='#2563eb'>Reported in " + year + "</font>", styles["Normal"]),
            Paragraph("<font size=7 color='#64748b'><b>AFFECTED (REPORTED)</b></font><br/><font size=14 color='#0f172a'><b>" + f"{kpi_evac:,}" + "</b></font><br/><font size=6.5 color='#0891b2'>Officer-reported figures</font>", styles["Normal"]),
            Paragraph("<font size=7 color='#64748b'><b>RESOLUTION RATE</b></font><br/><font size=14 color='#059669'><b>" + str(kpi_res_rate) + "</b></font><br/><font size=6.5 color='#10b981'>Of incidents reported this year</font>", styles["Normal"]),
            Paragraph("<font size=7 color='#64748b'><b>AVG RESPONSE SPEED</b></font><br/><font size=14 color='#0f172a'><b>" + str(kpi_resp_time) + "</b></font><br/><font size=6.5 color='#d97706'>Incident to first team assigned</font>", styles["Normal"]),
        ]
    ]
    t_kpi = Table(kpi_data, colWidths=[4.3 * cm, 4.3 * cm, 4.3 * cm, 4.3 * cm])
    t_kpi.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#f8fafc")),
        ("BOX", (0, 0), (-1, -1), 1, colors.HexColor("#cbd5e1")),
        ("INNERGRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#e2e8f0")),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ("LEFTPADDING", (0, 0), (-1, -1), 8),
    ]))
    elements.append(t_kpi)
    elements.append(Spacer(1, 10))

    # 1. Monthly Trends (Chart + Table)
    elements.append(Paragraph("1. Monthly Incident Trends & Resolution Performance", section_style))
    try:
        elements.append(_build_monthly_trends_drawing(data["monthly_trends"]))
        elements.append(Spacer(1, 4))
    except Exception as chart_err:
        logger.warning(f"Monthly chart render warning: {chart_err}")

    monthly_rows = []
    for row in data["monthly_trends"]:
        inc = row.get("incidents", 0)
        res = row.get("resolved", 0)
        rate = f"{round((res / inc) * 100, 1)}%" if inc > 0 else "N/A"
        monthly_rows.append([row["month"], str(inc), str(res), rate])
    elements.append(make_table(["Month", "Total Incidents", "Resolved", "Resolution Rate"], monthly_rows, [4.3, 4.3, 4.3, 4.3]))

    # 2. Disaster Types (Pie Chart + Table)
    elements.append(Spacer(1, 10))
    elements.append(Paragraph("2. Disaster Type Distribution", section_style))
    try:
        elements.append(_build_disaster_pie_drawing(data["disaster_types"]))
        elements.append(Spacer(1, 14))
    except Exception as chart_err:
        logger.warning(f"Disaster pie render warning: {chart_err}")

    elements.append(make_table(["Disaster Type", "Incident Count"],
        [[r.get("name", ""), str(r.get("value", 0))] for r in data["disaster_types"]], [9.0, 8.2]))

    # Page Break for Clean Layout
    elements.append(PageBreak())

    # 3. Agency Response Performance (Bar Chart + Table)
    elements.append(Paragraph("3. Agency Response Times & Dispatch Speed", section_style))
    try:
        elements.append(_build_agency_response_drawing(data["agency_response"]))
        elements.append(Spacer(1, 4))
    except Exception as chart_err:
        logger.warning(f"Agency bar chart render warning: {chart_err}")

    elements.append(make_table(["Agency", "Average Response Time (Minutes)"],
        [[r.get("agency", ""), _na(r.get("avg_mins"), " min")] for r in data["agency_response"]], [9.0, 8.2]))

    # 4. Resource Utilization (Visual Gauges + Table)
    elements.append(Spacer(1, 10))
    elements.append(Paragraph("4. Emergency Resource & Supply Stock Utilization", section_style))
    try:
        elements.append(_build_resource_util_drawing(data["resource_util"]))
        elements.append(Spacer(1, 4))
    except Exception as chart_err:
        logger.warning(f"Resource gauge render warning: {chart_err}")

    elements.append(make_table(["Supply Category", "Allocated Capacity (%)"],
        [[r.get("name", r.get("category", "")), f"{r.get('value', r.get('used', 0))}%"] for r in data["resource_util"]], [10.0, 7.2]))

    # 5. State & District Breakdown (13 States + Federal Territories)
    elements.append(Spacer(1, 10))
    elements.append(Paragraph("5. State Disaster Impact & District Performance Summary", section_style))
    state_table_rows = []
    for r in data["state_heatmap"]:
        st_name = r.get("state", "")
        cnt = str(r.get("count", 0))
        sev = r.get("severity") or "-"
        rate = _na(r.get("resolved_pct"), "%")
        avg_res = _na(r.get("avg_resolution_hours"), " h")
        pop = f"{r.get('affected_population', r.get('affectedPopulation', 0)):,}"
        districts_list = r.get("districts", [])
        dist_str = ", ".join(f"{d['district']} ({d['count']})" for d in districts_list[:3]) if districts_list else "-"
        state_table_rows.append([st_name, cnt, sev, rate, avg_res, pop, dist_str])

    elements.append(make_table(
        ["State / Territory", "Incidents", "Severity", "Resolved", "Avg to resolve", "Affected (rep.)", "Key Districts"],
        state_table_rows,
        [3.8, 1.8, 2.0, 2.0, 2.0, 2.5, 3.1]
    ))

    elements.append(Spacer(1, 15))
    elements.append(HRFlowable(width="100%", thickness=0.5, color=colors.HexColor("#cbd5e1"), spaceAfter=6))
    elements.append(Paragraph(
        "This executive analytical report is system-generated by Vanguard Emergency Operations & Disaster Management System (Vanguard EDMS). Data reflects live Supabase database state at time of export.",
        footer_style,
    ))

    doc.build(elements)
    buf.seek(0)
    return buf


# ─── State Summary CSV ────────────────────────────────────────────────────────

def generate_state_summary_csv(year: str) -> Generator[str, None, None]:
    """Generate CSV specifically for the State Disaster Impact & Performance Summary table."""
    data = analytics_service.get_state_heatmap(year=year)
    output = io.StringIO()
    writer = csv.writer(output)

    def flush() -> str:
        val = output.getvalue()
        output.truncate(0)
        output.seek(0)
        return val

    writer.writerow(["Vanguard EDMS — State Disaster Impact & Performance Summary"])
    writer.writerow([f"Evaluation Year: {year}"])
    writer.writerow([f"Generated At: {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}"])
    writer.writerow([])
    writer.writerow(["State / Territory", "Total Incidents", "Highest Severity", "Resolved %", "Avg Hours to Resolve", "Affected Population (reported)", "District Breakdown"])

    for item in data:
        state_name = item.get("state", "")
        count = item.get("count", 0)
        sev = item.get("severity") or "-"
        resp_rate = _na(item.get("resolved_pct"), "%")
        avg_res = _na(item.get("avg_resolution_hours"))
        pop = item.get("affected_population", item.get("affectedPopulation", 0))
        districts_str = "; ".join(f"{d['district']} ({d['count']})" for d in item.get("districts", []))
        writer.writerow([state_name, count, sev, resp_rate, avg_res, pop, districts_str])

    yield flush()


# ─── Official Situational Report PDF (NADMA) ──────────────────────────────────

def generate_sitrep_pdf(incident_id: str) -> IO[bytes]:
    """
    Generate an official Malaysian NADMA Situational Report (SITREP) PDF for a specific incident.
    """
    try:
        from reportlab.lib import colors
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
        from reportlab.lib.units import cm
        from reportlab.platypus import (
            SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle,
            HRFlowable,
        )
    except ImportError:
        raise HTTPException(status_code=500, detail="reportlab not installed. Run: uv add reportlab")

    from app.services.incident_service import get_incident_by_id
    from app.services.mission_service import list_rescue_teams, list_missions

    incident = get_incident_by_id(incident_id)
    all_teams = list_rescue_teams()
    all_missions = list_missions()

    # Public-facing reference id (e.g. INC-2026-001), falling back to the internal id.
    public_id = incident.get("displayId") or incident.get("display_id") or incident_id

    assigned_teams = [t for t in all_teams if t.get("assigned_incident_id") == incident_id]
    assigned_missions = [m for m in all_missions if m.get("incident_id") == incident_id]

    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf, pagesize=A4,
        rightMargin=1.5 * cm, leftMargin=1.5 * cm,
        topMargin=1.8 * cm, bottomMargin=1.8 * cm,
        title=f"SITREP-{public_id}",
    )
    styles = getSampleStyleSheet()

    header_title_style = ParagraphStyle("GovHeader", parent=styles["Heading1"], fontSize=13, fontName="Helvetica-Bold",
                                        textColor=colors.HexColor("#0f2942"), leading=15, spaceAfter=2)
    header_sub_style = ParagraphStyle("GovSub", parent=styles["Normal"], fontSize=9, fontName="Helvetica-Bold",
                                      textColor=colors.HexColor("#475569"), leading=11)
    doc_ref_style = ParagraphStyle("DocRef", parent=styles["Normal"], fontSize=8, fontName="Helvetica-Bold",
                                   textColor=colors.HexColor("#dc2626"), alignment=2)
    section_h2 = ParagraphStyle("SecH2", parent=styles["Heading2"], fontSize=11, fontName="Helvetica-Bold",
                                textColor=colors.HexColor("#1e3a8a"), spaceBefore=12, spaceAfter=6)
    body_style = ParagraphStyle("BodyS", parent=styles["Normal"], fontSize=9, leading=13, textColor=colors.HexColor("#1e293b"))
    body_bold = ParagraphStyle("BodyB", parent=styles["Normal"], fontSize=9, fontName="Helvetica-Bold", textColor=colors.HexColor("#0f172a"))
    # White cell style for table header rows rendered on dark backgrounds
    th_white = ParagraphStyle("ThWhite", parent=styles["Normal"], fontSize=9, fontName="Helvetica-Bold", textColor=colors.white)

    elements: List[Any] = []

    # 1. Government Header Banner
    header_data = [
        [
            Paragraph("AGENSI PENGURUSAN BENCANA NEGARA (NADMA)<br/><font size=8 color='#475569'>JABATAN PERDANA MENTERI · MALAYSIA</font>", header_title_style),
            Paragraph(f"<b>TERHAD / RESTRICTED</b><br/><font color='#64748b'>REF: {public_id}</font><br/><font color='#64748b'>TARIKH: {datetime.now(timezone.utc).strftime('%d/%m/%Y %H:%M')}</font>", doc_ref_style)
        ]
    ]
    t_head = Table(header_data, colWidths=[12.5 * cm, 5.5 * cm])
    t_head.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))
    elements.append(t_head)
    elements.append(HRFlowable(width="100%", thickness=2, color=colors.HexColor("#0f2942"), spaceAfter=10))

    # 2. Subject & Key Incident Telemetry
    elements.append(Paragraph(f"<b>LAPORAN SITUASI BENCANA (SITREP): {incident.get('title', '').upper()}</b>", header_title_style))
    loc_str = f"LOKASI: {incident.get('location', '').upper()}, {incident.get('district', '').upper()}, {incident.get('state', '').upper()}"
    elements.append(Paragraph(loc_str, header_sub_style))
    elements.append(Spacer(1, 8))

    meta_table_data = [
        [
            Paragraph("<b>Tahap Bencana</b>", body_bold),
            Paragraph(str(incident.get("disasterLevel", "Level 2: State")), body_style),
            Paragraph("<b>Tahap Keparahan</b>", body_bold),
            Paragraph(str(incident.get("severity", "High")), body_style),
        ],
        [
            Paragraph("<b>Masa Kejadian</b>", body_bold),
            Paragraph(str(incident.get("occurredAt") or incident.get("occurred_at") or incident.get("timestamp", "")), body_style),
            Paragraph("<b>Indeks Keutamaan AI</b>", body_bold),
            Paragraph(f"{incident.get('aiPriorityScore', 50)}/100", body_style),
        ],
        [
            Paragraph("<b>Sumber Laporan</b>", body_bold),
            Paragraph(str(incident.get("source", "NDCC Telemetry")), body_style),
            Paragraph("<b>Pegawai Pengesah</b>", body_bold),
            Paragraph(str(incident.get("verifiedBy") or "Pusat Kawalan Operasi NADMA"), body_style),
        ],
    ]
    meta_t = Table(meta_table_data, colWidths=[4.0 * cm, 5.0 * cm, 4.0 * cm, 5.0 * cm])
    meta_t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#f8fafc")),
        ("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
        ("INNERGRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#e2e8f0")),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
    ]))
    elements.append(meta_t)

    # 3. Impact & Casualty Summary Table
    elements.append(Paragraph("1. Ringkasan Impak Mangsa & Infrastruktur", section_h2))
    impact_data = [
        [Paragraph("Parameter", th_white), Paragraph("Nilai / Status Semasa", th_white), Paragraph("Catatan Agensi", th_white)],
        [Paragraph("Anggaran Mangsa Terjejas", body_style), Paragraph(f"{incident.get('affectedPopulation', 0):,} orang", body_bold), Paragraph("Kawasan Zon Merah & Pusat Pemindahan", body_style)],
        [Paragraph("Jumlah Kematian / Kecederaan", body_style), Paragraph(f"{incident.get('casualtiesCount', 0)} kes", body_bold), Paragraph("Disahkan KKM / PDRM", body_style)],
        [Paragraph("Kerosakan Infrastruktur", body_style), Paragraph(str(incident.get("infrastructureDamage", "None")), body_bold), Paragraph("Jalan perhubungan & utiliti awam", body_style)],
        [Paragraph("Indeks Kebolehcapaian", body_style), Paragraph(f"{incident.get('accessibilityScore', 50)}/100", body_bold), Paragraph("Laluan dipantau JKR & APM", body_style)],
        [Paragraph("Keadaan Cuaca Semasa", body_style), Paragraph(str(incident.get("weatherCondition", "Hujan Lebat")), body_bold), Paragraph("Radar MetMalaysia", body_style)],
    ]
    impact_t = Table(impact_data, colWidths=[6.0 * cm, 5.5 * cm, 6.5 * cm])
    impact_t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1e3a8a")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
        ("ROWBACKGROUND", (0, 1), (-1, -1), [colors.HexColor("#f8fafc"), colors.white]),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
    ]))
    elements.append(impact_t)

    # 4. Situation Narrative
    elements.append(Paragraph("2. Perihalan Terperinci Situasi Lapangan", section_h2))
    elements.append(Paragraph(incident.get("description", "Tiada maklumat tambahan."), body_style))

    # 5. Assigned Response Units & Missions
    elements.append(Paragraph("3. Status Kerahan Pasukan Penyelamat (SAR)", section_h2))
    if assigned_teams:
        team_data = [[Paragraph("Pasukan", th_white), Paragraph("Agensi", th_white), Paragraph("Anggota", th_white), Paragraph("Komander", th_white), Paragraph("Status", th_white)]]
        for t in assigned_teams:
            team_data.append([
                Paragraph(t.get("name", ""), body_style),
                Paragraph(t.get("agency", ""), body_style),
                Paragraph(f"{t.get('personnel_count', 0)} pax", body_style),
                Paragraph(t.get("commander", ""), body_style),
                Paragraph(t.get("status", ""), body_bold),
            ])
        team_t = Table(team_data, colWidths=[5.5 * cm, 3.0 * cm, 2.5 * cm, 4.0 * cm, 3.0 * cm])
        team_t.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#334155")),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
            ("TOPPADDING", (0, 0), (-1, -1), 3),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
            ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ]))
        elements.append(team_t)
    else:
        elements.append(Paragraph("<i>Tiada pasukan khusus yang dikerah pada masa ini. Pemantauan berterusan oleh bilik gerakan daerah.</i>", body_style))

    # 6. Verification & Endorsement Block
    elements.append(Spacer(1, 15))
    sig_data = [
        [
            Paragraph("<b>Disediakan Oleh:</b><br/>Pusat Kawalan Operasi Bencana (PKOB)<br/>Agensi Pengurusan Bencana Negara (NADMA)", body_style),
            Paragraph("<b>Disahkan Oleh:</b><br/><br/><br/><br/>_____________________________<br/><font size='8' color='#64748b'>Nama &amp; Cop Rasmi</font>", body_style),
        ]
    ]
    sig_t = Table(sig_data, colWidths=[10.0 * cm, 8.0 * cm])
    sig_t.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 12),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 20),
    ]))
    elements.append(sig_t)

    doc.build(elements)
    buf.seek(0)
    return buf


# ─── Creative AI Disaster Poster PDF ──────────────────────────────────────────

def generate_sitrep_poster(incident_id: str) -> IO[bytes]:
    """
    Generate a visual, creative AI Public Disaster Advisory & Evacuation Poster PDF.
    """
    try:
        from reportlab.lib import colors
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
        from reportlab.lib.units import cm
        from reportlab.platypus import (
            SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle,
            HRFlowable,
        )
    except ImportError:
        raise HTTPException(status_code=500, detail="reportlab not installed. Run: uv add reportlab")

    from app.services.incident_service import get_incident_by_id

    incident = get_incident_by_id(incident_id)
    severity = incident.get("severity", "High")

    # Public-facing reference id (e.g. INC-2026-001), falling back to the internal id.
    public_id = incident.get("displayId") or incident.get("display_id") or incident_id

    sev_bg = colors.HexColor("#dc2626") if severity == "Critical" else (
        colors.HexColor("#ea580c") if severity == "High" else colors.HexColor("#d97706")
    )

    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf, pagesize=A4,
        rightMargin=1.5 * cm, leftMargin=1.5 * cm,
        topMargin=1.5 * cm, bottomMargin=1.5 * cm,
        title=f"POSTER-{public_id}",
    )
    styles = getSampleStyleSheet()

    poster_banner_style = ParagraphStyle("PBanner", parent=styles["Heading1"], fontSize=18, fontName="Helvetica-Bold",
                                         textColor=colors.white, alignment=1, leading=22)
    poster_sub_style = ParagraphStyle("PSub", parent=styles["Normal"], fontSize=10, fontName="Helvetica-Bold",
                                      textColor=colors.white, alignment=1, leading=13)
    card_title = ParagraphStyle("CTitle", parent=styles["Heading2"], fontSize=12, fontName="Helvetica-Bold",
                                textColor=colors.HexColor("#0f172a"), spaceBefore=6, spaceAfter=4)
    body_text = ParagraphStyle("PBody", parent=styles["Normal"], fontSize=10, leading=14, textColor=colors.HexColor("#334155"))
    alert_bullet = ParagraphStyle("ABullet", parent=styles["Normal"], fontSize=10, fontName="Helvetica-Bold",
                                  textColor=colors.HexColor("#991b1b"), leading=15)
    hotline_style = ParagraphStyle("Hotline", parent=styles["Normal"], fontSize=11, fontName="Helvetica-Bold",
                                   textColor=colors.HexColor("#1e3a8a"), alignment=1)

    elements: List[Any] = []

    # 1. Top Warning Hero Banner
    banner_data = [
        [Paragraph("⚠️ AMARAN BENCANA & ARAHAN KESELAMATAN ⚠️", poster_banner_style)],
        [Paragraph(f"AGENSI PENGURUSAN BENCANA NEGARA (NADMA) · STATUS: {severity.upper()} SEVERITY", poster_sub_style)],
    ]
    t_banner = Table(banner_data, colWidths=[18.0 * cm])
    t_banner.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), sev_bg),
        ("ALIGN", (0, 0), (-1, -1), "CENTER"),
        ("TOPPADDING", (0, 0), (-1, -1), 10),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 10),
    ]))
    elements.append(t_banner)
    elements.append(Spacer(1, 10))

    # 2. Main Disaster Title & Location Block
    elements.append(Paragraph(f"<b>{incident.get('title', 'Kawasan Bencana')}</b>", ParagraphStyle("TitleMain", parent=styles["Heading1"], fontSize=16, fontName="Helvetica-Bold", textColor=colors.HexColor("#0f172a"))))
    elements.append(Paragraph(f"📍 <b>Kawasan Terjejas:</b> {incident.get('location', '')}, {incident.get('district', '')}, {incident.get('state', '')}", body_text))
    elements.append(Spacer(1, 8))

    # 3. AI Urgency & Threat Metrics Grid
    metrics_data = [
        [
            Paragraph(f"<b>Indeks Keutamaan AI</b><br/><font size=14 color='#1e3a8a'><b>{incident.get('aiPriorityScore', 80)}/100</b></font>", body_text),
            Paragraph(f"<b>Anggaran Mangsa</b><br/><font size=14 color='#dc2626'><b>{incident.get('affectedPopulation', 0):,}</b></font>", body_text),
            Paragraph(f"<b>Status Kebolehcapaian</b><br/><font size=14 color='#d97706'><b>{incident.get('accessibilityScore', 50)}/100</b></font>", body_text),
        ]
    ]
    metrics_t = Table(metrics_data, colWidths=[6.0 * cm, 6.0 * cm, 6.0 * cm])
    metrics_t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#f1f5f9")),
        ("BOX", (0, 0), (-1, -1), 1, colors.HexColor("#cbd5e1")),
        ("INNERGRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#e2e8f0")),
        ("ALIGN", (0, 0), (-1, -1), "CENTER"),
        ("TOPPADDING", (0, 0), (-1, -1), 8),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
    ]))
    elements.append(metrics_t)
    elements.append(Spacer(1, 12))

    # 4. Immediate Safety Instructions & Action Directives
    elements.append(Paragraph("TINDAKAN SEGERA UNTUK PENDUDUK / ORANG AWAM", card_title))
    instructions = [
        "1. Segera berpindah ke Pusat Pemindahan Sementara (PPS) yang telah diwartakan jika diarahkan.",
        "2. Patuhi arahan pihak berkuasa (PDRM, APM, BOMBA) dan jangan meredah laluan air deras.",
        "3. Simpan dokumen penting, bekalan perubatan kecemasan, dan telefon bimbit dalam beg kalis air.",
        "4. Matikan bekalan elektrik dan gas utama sebelum meninggalkan kediaman.",
        "5. Elakkan menyebarkan berita yang tidak sahih. Dapatkan info rasmi melalui saluran NADMA.",
    ]
    for inst in instructions:
        elements.append(Paragraph(f"• {inst}", body_text))
        elements.append(Spacer(1, 3))

    elements.append(Spacer(1, 10))

    # 5. Situation Summary Box
    summary_data = [
        [
            Paragraph("<b>Analisis & Ramalan AI Smart Command:</b><br/>" + str(incident.get("description", "Pantau paras air dan keadaan cuaca.")), body_text)
        ]
    ]
    summary_t = Table(summary_data, colWidths=[18.0 * cm])
    summary_t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#eff6ff")),
        ("BOX", (0, 0), (-1, -1), 1, colors.HexColor("#93c5fd")),
        ("TOPPADDING", (0, 0), (-1, -1), 8),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
        ("LEFTPADDING", (0, 0), (-1, -1), 8),
    ]))
    elements.append(summary_t)
    elements.append(Spacer(1, 12))

    # 6. Emergency Hotlines Footer Box
    hotline_data = [
        [
            Paragraph("📞 TALIAN KECEMASAN 24 JAM / EMERGENCY HOTLINES<br/><font size=9 color='#334155'>Kecemasan: <b>999</b> · Bilik Gerakan NADMA: <b>03-8888 2010</b> · APM: <b>03-8920 6000</b></font>", hotline_style)
        ]
    ]
    hotline_t = Table(hotline_data, colWidths=[18.0 * cm])
    hotline_t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#f8fafc")),
        ("BOX", (0, 0), (-1, -1), 1.5, colors.HexColor("#0f172a")),
        ("TOPPADDING", (0, 0), (-1, -1), 8),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
    ]))
    elements.append(hotline_t)

    doc.build(elements)
    buf.seek(0)
    return buf

