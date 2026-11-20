"""
export_service.py — Vanguard Analytics Export
Generates CSV and PDF executive reports from live Supabase data.
- CSV: Python stdlib csv module → streaming generator
- PDF: reportlab for structured, styled report generation
"""
import csv
from datetime import datetime
import io
import re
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
from app.services.base import MYR_TIMEZONE, get_myr_now


# ─── Helpers ──────────────────────────────────────────────────────────────────

def _na(value: Any, suffix: str = "") -> str:
    """Display a possibly-missing figure; missing data is shown as "n/a", never estimated."""
    return "n/a" if value is None else f"{value}{suffix}"


def _label(period: str) -> str:
    """Display name of a period key: "2026" or "NEM 2025/26 (Nov 2025 – Mar 2026)"."""
    return analytics_service.period_label(period)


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
    writer.writerow([f"Period: {_label(year)}"])
    writer.writerow([f"Generated: {get_myr_now().strftime('%Y-%m-%d %H:%M MYT')}"])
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

    ws1.cell(row=1, column=1, value=f"Vanguard EDMS — Monthly Incident & Resolution Trends ({_label(year)})").font = title_font
    ws1.cell(row=2, column=1, value=f"Generated: {get_myr_now().strftime('%Y-%m-%d %H:%M MYT')} | Confidential").font = subtitle_font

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

    ws2.cell(row=1, column=1, value=f"Vanguard EDMS — Disaster Type & Severity Distribution ({_label(year)})").font = title_font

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

    ws3.cell(row=1, column=1, value=f"Vanguard EDMS — Agency Response & Squad Deployment ({_label(year)})").font = title_font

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

    ws4.cell(row=1, column=1, value=f"Vanguard EDMS — State Disaster Impact & Response Performance ({_label(year)})").font = title_font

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

    ws5.cell(row=1, column=1, value=f"Vanguard EDMS — Emergency Resource Inventory Utilization ({_label(year)})").font = title_font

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


_PDF_FONT = "Helvetica"
_PDF_FONT_BOLD = "Helvetica-Bold"
_INK = "#334155"
_MUTED = "#64748b"
_GRID = "#e2e8f0"
_TYPE_PALETTE = ["#2563eb", "#f59e0b", "#ef4444", "#10b981", "#8b5cf6", "#06b6d4", "#64748b", "#ca8a04", "#be123c"]


def _num(value: Any) -> float:
    try:
        return float(value or 0)
    except (TypeError, ValueError):
        return 0.0


def _nice_max(value: float, minimum: float = 5.0) -> float:
    """A round axis top at or above ``value``: 5, 10, 20, 50, 100, 200, ..."""
    top = max(value, minimum)
    step = 1.0
    while True:
        for m in (1, 2, 5):
            if m * step >= top:
                return m * step
        step *= 10


def _style_axes(bc: Any, colors: Any) -> None:
    for axis in (bc.categoryAxis, bc.valueAxis):
        axis.labels.fontName = _PDF_FONT
        axis.labels.fillColor = colors.HexColor(_MUTED)
        axis.strokeColor = colors.HexColor("#cbd5e1")
    bc.categoryAxis.labels.fontSize = 7.5
    bc.categoryAxis.labels.dy = -6
    bc.valueAxis.labels.fontSize = 7
    bc.valueAxis.visibleGrid = True
    bc.valueAxis.gridStrokeColor = colors.HexColor(_GRID)
    bc.valueAxis.gridStrokeWidth = 0.5


def _legend_row(d: Any, x: float, y: float, items: List[tuple], colors: Any) -> None:
    """Small square + label pairs laid out left to right, starting at (x, y)."""
    from reportlab.graphics.shapes import Rect, String
    from reportlab.pdfbase.pdfmetrics import stringWidth

    for color, label in items:
        d.add(Rect(x, y - 1, 7, 7, fillColor=colors.HexColor(color), strokeColor=None))
        d.add(String(x + 10, y, label, fontName=_PDF_FONT, fontSize=7.5, fillColor=colors.HexColor(_INK)))
        x += 10 + stringWidth(label, _PDF_FONT, 7.5) + 14


def _build_monthly_trends_drawing(trends: List[Dict[str, Any]], width: float = 470) -> Any:
    """Grouped bars per month: incidents reported and how many are now resolved."""
    from reportlab.graphics.shapes import Drawing
    from reportlab.graphics.charts.barcharts import VerticalBarChart
    from reportlab.lib import colors

    months = [str(t.get("month") or "")[:3] for t in (trends or [])] or ["-"]
    inc = [_num(t.get("incidents")) for t in (trends or [])] or [0.0]
    res = [_num(t.get("resolved")) for t in (trends or [])] or [0.0]

    d = Drawing(width, 150)
    bc = VerticalBarChart()
    bc.x, bc.y, bc.height, bc.width = 30, 22, 100, width - 40
    bc.data = [inc, res]
    bc.categoryAxis.categoryNames = months
    bc.valueAxis.valueMin = 0
    bc.valueAxis.valueMax = _nice_max(max(inc + res))
    bc.valueAxis.valueStep = bc.valueAxis.valueMax / 5
    bc.groupSpacing = 6 if len(months) > 6 else 30
    bc.barSpacing = 1
    bc.bars[0].fillColor = colors.HexColor("#2563eb")
    bc.bars[1].fillColor = colors.HexColor("#10b981")
    for i in (0, 1):
        bc.bars[i].strokeColor = None
    _style_axes(bc, colors)
    d.add(bc)
    _legend_row(d, 30, 138, [("#2563eb", "Incidents reported"), ("#10b981", "Resolved")], colors)
    return d


def _build_disaster_pie_drawing(types_data: List[Dict[str, Any]], width: float = 470) -> Any:
    """Donut of the hazard types that occurred, with a legend of counts and shares beside it."""
    from reportlab.graphics.shapes import Drawing, Rect, String
    from reportlab.graphics.charts.piecharts import Pie
    from reportlab.lib import colors

    rows = [(str(t.get("name") or "Type"), _num(t.get("value", t.get("count")))) for t in (types_data or [])]
    rows = [r for r in rows if r[1] > 0]
    total = sum(v for _n, v in rows)
    height = max(130, 22 + 16 * len(rows))
    d = Drawing(width, height)
    if not rows:
        d.add(String(0, height / 2, "No incidents in this period.", fontName=_PDF_FONT, fontSize=9,
                     fillColor=colors.HexColor(_MUTED)))
        return d

    pc = Pie()
    size = 110
    pc.x, pc.y, pc.width, pc.height = 20, (height - size) / 2, size, size
    pc.data = [v for _n, v in rows]
    pc.labels = None
    pc.innerRadiusFraction = 0.55
    pc.strokeWidth = 0
    for i in range(len(rows)):
        pc.slices[i].fillColor = colors.HexColor(_TYPE_PALETTE[i % len(_TYPE_PALETTE)])
        pc.slices[i].strokeColor = colors.white
        pc.slices[i].strokeWidth = 1
    d.add(pc)
    d.add(String(20 + size / 2, height / 2 - 4, f"{int(total)}", fontName=_PDF_FONT_BOLD, fontSize=13,
                 fillColor=colors.HexColor("#0f172a"), textAnchor="middle"))

    x0 = 170
    y = height / 2 + (len(rows) - 1) * 8
    for i, (name, v) in enumerate(rows):
        d.add(Rect(x0, y - 1, 8, 8, fillColor=colors.HexColor(_TYPE_PALETTE[i % len(_TYPE_PALETTE)]), strokeColor=None))
        d.add(String(x0 + 14, y, name, fontName=_PDF_FONT, fontSize=8.5, fillColor=colors.HexColor(_INK)))
        d.add(String(width - 10, y, f"{int(v)}  ({v / total * 100:.0f}%)", fontName=_PDF_FONT_BOLD, fontSize=8.5,
                     fillColor=colors.HexColor("#0f172a"), textAnchor="end"))
        y -= 16
    return d


def _build_agency_response_drawing(agency_data: List[Dict[str, Any]], width: float = 470) -> Any:
    """Average minutes from incident to first team assigned, per agency (blank when not measured)."""
    from reportlab.graphics.shapes import Drawing
    from reportlab.graphics.charts.barcharts import VerticalBarChart
    from reportlab.lib import colors

    agencies = [str(a.get("agency") or "-") for a in (agency_data or [])] or ["-"]
    mins = [_num(a.get("avg_mins")) for a in (agency_data or [])] or [0.0]

    d = Drawing(width, 125)
    bc = VerticalBarChart()
    bc.x, bc.y, bc.height, bc.width = 34, 20, 90, width - 44
    bc.data = [mins]
    bc.categoryAxis.categoryNames = agencies
    bc.valueAxis.valueMin = 0
    bc.valueAxis.valueMax = _nice_max(max(mins), 30)
    bc.valueAxis.valueStep = bc.valueAxis.valueMax / 5
    bc.groupSpacing = 25
    bc.bars[0].fillColor = colors.HexColor("#2563eb")
    bc.bars[0].strokeColor = None
    bc.barLabelFormat = "%d"
    bc.barLabels.fontName = _PDF_FONT
    bc.barLabels.fontSize = 7
    bc.barLabels.nudge = 6
    _style_axes(bc, colors)
    d.add(bc)
    return d


def _build_resource_util_drawing(res_data: List[Dict[str, Any]], width: float = 470) -> Any:
    """One progress bar per supply category: share of stock allocated."""
    from reportlab.graphics.shapes import Drawing, Rect, String
    from reportlab.lib import colors

    items = (res_data or [])[:6]
    d = Drawing(width, max(20, 20 * len(items)))
    label_w, value_w = 140, 40
    track = width - label_w - value_w - 10
    for idx, item in enumerate(items):
        name = str(item.get("name") or item.get("category") or "Resource")
        val = int(min(100, max(0, _num(item.get("value", item.get("used"))))))
        y = d.height - 14 - idx * 20
        color = "#ef4444" if val > 80 else "#f59e0b" if val > 50 else "#10b981"
        d.add(String(0, y + 1, name[:28], fontName=_PDF_FONT, fontSize=8.5, fillColor=colors.HexColor(_INK)))
        d.add(Rect(label_w, y, track, 8, rx=4, ry=4, fillColor=colors.HexColor("#f1f5f9"), strokeColor=None))
        if val:
            d.add(Rect(label_w, y, max(8, track * val / 100), 8, rx=4, ry=4, fillColor=colors.HexColor(color), strokeColor=None))
        d.add(String(width, y + 1, f"{val}%", fontName=_PDF_FONT_BOLD, fontSize=8.5,
                     fillColor=colors.HexColor("#0f172a"), textAnchor="end"))
    return d


def generate_pdf(year: str) -> IO[bytes]:
    """Executive analytics report (A4 PDF) for a year or monsoon season."""
    try:
        from reportlab.lib import colors
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
        from reportlab.lib.units import cm
        from reportlab.platypus import (
            SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, HRFlowable, KeepTogether,
        )
    except ImportError:
        raise HTTPException(status_code=500, detail="reportlab not installed. Run: uv add reportlab")

    data = _fetch_all_analytics(year)
    label = _label(year)
    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf, pagesize=A4, rightMargin=1.8 * cm, leftMargin=1.8 * cm, topMargin=1.8 * cm, bottomMargin=1.8 * cm,
        title=f"Vanguard EDMS Executive Report {label}",
    )
    W = doc.width
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle("VTitle", parent=styles["Title"], fontName=_PDF_FONT_BOLD, fontSize=20,
                                 leading=24, textColor=colors.HexColor("#0f172a"), alignment=0, spaceAfter=2)
    subtitle_style = ParagraphStyle("VSubtitle", parent=styles["Normal"], fontSize=10.5, leading=14,
                                    textColor=colors.HexColor(_MUTED), spaceAfter=4)
    meta_style = ParagraphStyle("VMeta", parent=styles["Normal"], fontSize=8, textColor=colors.HexColor(_MUTED))
    section_style = ParagraphStyle("VSection", parent=styles["Heading2"], fontName=_PDF_FONT_BOLD, fontSize=12,
                                   leading=15, textColor=colors.HexColor("#1e40af"), spaceBefore=16, spaceAfter=8)
    cell_style = ParagraphStyle("VCell", parent=styles["Normal"], fontSize=8.5, leading=11, textColor=colors.HexColor("#1e293b"))
    head_style = ParagraphStyle("VHead", parent=cell_style, fontName=_PDF_FONT_BOLD, textColor=colors.white)
    note_style = ParagraphStyle("VNote", parent=styles["Normal"], fontSize=7.5, leading=10, textColor=colors.HexColor(_MUTED))

    def make_table(headers: List[str], rows: List[List[Any]], fractions: List[float], align_right: tuple = ()) -> Table:
        """Full-width table; every cell wraps, numeric columns can be right-aligned."""
        def para(v: Any, st: Any, col: int) -> Paragraph:
            if col in align_right:
                st = ParagraphStyle(f"{st.name}R", parent=st, alignment=2)
            return Paragraph(str(v), st)

        body = [[para(h, head_style, i) for i, h in enumerate(headers)]]
        body += [[para(v, cell_style, i) for i, v in enumerate(r)] for r in rows]
        t = Table(body, colWidths=[W * f for f in fractions], repeatRows=1)
        t.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1e40af")),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f8fafc")]),
            ("LINEBELOW", (0, 0), (-1, -1), 0.5, colors.HexColor(_GRID)),
            ("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("TOPPADDING", (0, 0), (-1, -1), 4),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ("LEFTPADDING", (0, 0), (-1, -1), 6),
            ("RIGHTPADDING", (0, 0), (-1, -1), 6),
        ]))
        return t

    def section(title: str, *parts: Any) -> KeepTogether:
        """Heading kept on the same page as what follows it."""
        return KeepTogether([Paragraph(title, section_style), *parts])

    def chart(builder: Any, *args: Any) -> List[Any]:
        try:
            return [builder(*args, W), Spacer(1, 8)]
        except Exception as chart_err:  # noqa: BLE001 — the table still shows the figures
            logger.warning(f"PDF chart render warning: {chart_err}")
            return []

    el: List[Any] = []
    gen_ts = get_myr_now().strftime("%d %B %Y, %H:%M MYT")
    el.append(Paragraph("VANGUARD EDMS", title_style))
    el.append(Paragraph(f"Executive Disaster Intelligence &amp; Response Analytics Report · {label}", subtitle_style))
    el.append(Paragraph(f"Generated {gen_ts} · Classification: RESTRICTED · NADMA EOC Command", meta_style))
    el.append(HRFlowable(width="100%", thickness=1.5, color=colors.HexColor("#1e40af"), spaceBefore=6, spaceAfter=12))

    # KPI strip
    summary = data.get("summary") or {}
    vs = summary.get("comparison_label") or summary.get("comparison_year") or "previous period"

    def kpi(title: str, value: str, sub: str, color: str) -> Paragraph:
        return Paragraph(
            f"<font size=7 color='{_MUTED}'><b>{title}</b></font><br/>"
            f"<font size=15 color='{color}'><b>{value}</b></font><br/>"
            f"<font size=7 color='{_MUTED}'>{sub}</font>", ParagraphStyle("K", parent=cell_style, leading=17))

    trend = summary.get("incident_trend_pct")
    kpis = Table([[
        kpi("TOTAL INCIDENTS", f"{summary.get('total_incidents', 0):,}",
            f"{'+' if (trend or 0) > 0 else ''}{trend}% vs {vs}" if trend is not None else f"No {vs} data", "#0f172a"),
        kpi("AFFECTED (REPORTED)", f"{summary.get('total_affected_reported', 0):,}", "Officer-reported figures", "#0f172a"),
        kpi("RESOLUTION RATE", _na(summary.get("resolution_rate"), "%"), "Of incidents in the period", "#059669"),
        kpi("AVG RESPONSE", _na(summary.get("avg_response_time_min"), " min"), "Incident to first team assigned", "#0f172a"),
    ]], colWidths=[W / 4] * 4)
    kpis.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#f8fafc")),
        ("BOX", (0, 0), (-1, -1), 0.6, colors.HexColor("#cbd5e1")),
        ("LINEAFTER", (0, 0), (-2, -1), 0.5, colors.HexColor(_GRID)),
        ("TOPPADDING", (0, 0), (-1, -1), 8), ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
        ("LEFTPADDING", (0, 0), (-1, -1), 10),
    ]))
    el.append(kpis)

    # 1. Monthly trends
    monthly_rows = []
    for row in data["monthly_trends"]:
        inc, res = int(_num(row.get("incidents"))), int(_num(row.get("resolved")))
        monthly_rows.append([row["month"], inc, res, f"{res / inc * 100:.1f}%" if inc else "–"])
    el.append(section("1. Monthly Incident Trends &amp; Resolution",
                      *chart(_build_monthly_trends_drawing, data["monthly_trends"]),
                      make_table(["Month", "Incidents", "Resolved", "Resolution rate"], monthly_rows,
                                 [0.31, 0.23, 0.23, 0.23], align_right=(1, 2, 3))))

    # 2. Disaster types (only types that occurred)
    occurred = [r for r in data["disaster_types"] if _num(r.get("value")) > 0]
    type_total = sum(_num(r.get("value")) for r in occurred)
    parts: List[Any] = chart(_build_disaster_pie_drawing, data["disaster_types"])
    if occurred:
        parts.append(make_table(["Disaster type", "Incidents", "Share"],
                                [[r.get("name", ""), int(_num(r.get("value"))), f"{_num(r.get('value')) / type_total * 100:.0f}%"]
                                 for r in occurred], [0.54, 0.23, 0.23], align_right=(1, 2)))
        none = [r.get("name", "") for r in data["disaster_types"] if _num(r.get("value")) <= 0]
        if none:
            parts += [Spacer(1, 3), Paragraph(f"No incidents of: {', '.join(none)}.", note_style)]
    el.append(section("2. Disaster Type Distribution", *parts))

    # 3. Agency response
    el.append(section("3. Agency Response Times",
                      *chart(_build_agency_response_drawing, data["agency_response"]),
                      make_table(["Agency", "Average minutes to first team assigned", "Dispatches measured"],
                                 [[r.get("agency", ""), _na(r.get("avg_mins"), " min"), r.get("samples", 0)]
                                  for r in data["agency_response"]], [0.3, 0.45, 0.25], align_right=(1, 2))))

    # 4. Resources
    res_rows = [[r.get("name", r.get("category", "")), f"{int(_num(r.get('value', r.get('used'))))}%"] for r in data["resource_util"]]
    el.append(section("4. Emergency Supply Stock Utilisation",
                      *chart(_build_resource_util_drawing, data["resource_util"]),
                      make_table(["Supply category", "Share of stock allocated"], res_rows, [0.6, 0.4], align_right=(1,))))

    # 5. States (only those with incidents)
    states = [r for r in data["state_heatmap"] if r.get("count")]
    if states:
        state_rows = [[
            r.get("state", ""), r.get("count", 0), r.get("severity") or "–", _na(r.get("resolved_pct"), "%"),
            _na(r.get("avg_resolution_hours"), " h"), f"{int(_num(r.get('affected_population'))):,}",
            ", ".join(f"{dd['district']} ({dd['count']})" for dd in (r.get("districts") or [])) or "–",
        ] for r in states]
        quiet = len(data["state_heatmap"]) - len(states)
        el.append(section(
            "5. State Disaster Impact &amp; District Summary",
            make_table(["State / territory", "Incidents", "Highest severity", "Resolved", "Avg time to resolve",
                        "Affected (reported)", "Districts (incidents)"],
                       state_rows, [0.15, 0.10, 0.12, 0.115, 0.12, 0.13, 0.265], align_right=(1, 3, 4, 5)),
            Spacer(1, 3),
            Paragraph(f"{quiet} other states and territories had no incidents in {label}." if quiet else "", note_style),
        ))
    else:
        el.append(section("5. State Disaster Impact &amp; District Summary",
                          Paragraph(f"No incidents in {label}.", cell_style)))

    el.append(Spacer(1, 16))
    el.append(HRFlowable(width="100%", thickness=0.5, color=colors.HexColor("#cbd5e1"), spaceAfter=6))
    el.append(Paragraph(
        "System-generated by Vanguard Emergency Operations &amp; Disaster Management System. "
        "Figures reflect the live database at the time of export; missing values are shown as n/a, never estimated.",
        note_style,
    ))
    doc.build(el)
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
    writer.writerow([f"Period: {_label(year)}"])
    writer.writerow([f"Generated At: {get_myr_now().strftime('%Y-%m-%d %H:%M MYT')}"])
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

def _fmt_myr(value: Any) -> str:
    """A stored timestamp as Malaysia time, e.g. '09/11/2026 17:30 MYT'.

    Accepts an ISO string or datetime. A value without a zone is taken as
    already in Malaysia time. Anything unreadable is shown as given.
    """
    if not value:
        return "-"
    if isinstance(value, datetime):
        dt = value
    else:
        try:
            dt = datetime.fromisoformat(str(value).strip().replace("Z", "+00:00"))
        except ValueError:
            return str(value)
    dt = dt.replace(tzinfo=MYR_TIMEZONE) if dt.tzinfo is None else dt.astimezone(MYR_TIMEZONE)
    return dt.strftime("%d/%m/%Y %H:%M MYT")


def _join_place(*pieces: Any) -> str:
    """Address pieces as one line without repeats.

    The stored location is often already a full address, so adding the
    district and state again repeated them. A part is dropped when it was
    already said (ignoring case and any postcode, so "Teluk Intan" after
    "36000 Teluk Intan" goes). A bare postcode is also dropped when an earlier
    part holds it ("36000 Teluk Intan"), and a later part holding it replaces
    the bare postcode. Names are only matched whole, so "Perak" stays next to
    "Hilir Perak".
    """
    def holds(whole: str, code: str) -> bool:
        return code.isdigit() and re.search(rf"(^|\D){code}(\D|$)", whole) is not None

    def name(part: str) -> str:
        return " ".join(re.sub(r"\d+", " ", part).split()).lower()

    kept: List[str] = []
    for piece in pieces:
        for raw in str(piece or "").split(","):
            part = raw.strip()
            if not part or any((name(part) and name(k) == name(part)) or holds(k, part) for k in kept):
                continue
            bare = next((i for i, k in enumerate(kept) if holds(part, k)), None)
            if bare is None:
                kept.append(part)
            else:
                kept[bare] = part
    return ", ".join(kept)


# The SITREP is in Malay; stored values are English codes, so they are shown
# in Malay here. Anything not listed is shown as stored.
_MS_VALUES: Dict[str, str] = {
    # severity
    "critical": "Kritikal", "high": "Tinggi", "medium": "Sederhana", "low": "Rendah",
    # disaster level (Arahan NADMA No. 1)
    "level 1: district": "Tahap 1: Daerah", "level 2: state": "Tahap 2: Negeri",
    "level 3: federal": "Tahap 3: Persekutuan",
    # report source
    "citizen report": "Laporan Awam", "sensor alert": "Amaran Sensor",
    "early warning": "Amaran Awal", "emergency alert": "Amaran Kecemasan",
    "unverified report": "Laporan Belum Disahkan", "officer report": "Laporan Pegawai",
    "ndcc telemetry": "Telemetri NDCC",
    # infrastructure damage
    "severe": "Teruk", "moderate": "Sederhana", "minor": "Kecil", "none": "Tiada",
    # team status
    "available": "Sedia", "deployed": "Dikerah", "en route": "Dalam Perjalanan",
    "off duty": "Tidak Bertugas",
}


def _ms(value: Any) -> str:
    """A stored English value in Malay, for the SITREP."""
    text = str(value if value is not None else "").strip()
    return _MS_VALUES.get(text.lower(), text) or "-"


def _md_to_pdf(text: Any) -> str:
    """AI or feed text with Markdown, as ReportLab paragraph markup.

    Escapes &, < and >, turns **bold** and *italic* into tags, # headings
    into bold lines, "- " / "* " bullets into "•" lines, and line breaks
    into <br/>, so no raw ** shows in the PDF.
    """
    src = str(text or "").replace("\r\n", "\n").strip()
    if not src:
        return ""
    src = src.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    lines = []
    for line in src.split("\n"):
        stripped = line.strip()
        heading = re.match(r"^#{1,6}\s+(.*)$", stripped)
        if heading:
            stripped = f"**{heading.group(1)}**"
        bullet = re.match(r"^[-*•]\s+(.*)$", stripped)
        if bullet:
            stripped = f"• {bullet.group(1)}"
        lines.append(stripped)
    out = "<br/>".join(lines)
    out = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", out)
    out = re.sub(r"__(.+?)__", r"<b>\1</b>", out)
    out = re.sub(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])", r"<i>\1</i>", out)
    return out.replace("**", "")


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
            Paragraph(f"<b>TERHAD / RESTRICTED</b><br/><font color='#64748b'>REF: {public_id}</font><br/><font color='#64748b'>TARIKH: {get_myr_now().strftime('%d/%m/%Y %H:%M')}</font>", doc_ref_style)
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
    # Upper-case before escaping, so "&amp;" doesn't become "&AMP;".
    title = re.sub(r"\*\*|__|`|^#+\s*", "", str(incident.get("title") or "")).upper()
    title = title.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    elements.append(Paragraph(f"<b>LAPORAN SITUASI BENCANA (SITREP): {title}</b>", header_title_style))
    place = _join_place(incident.get("location"), incident.get("district"), incident.get("state")) or "-"
    loc_str = f"LOKASI: {place.upper()}"
    elements.append(Paragraph(loc_str, header_sub_style))
    elements.append(Spacer(1, 8))

    meta_table_data = [
        [
            Paragraph("<b>Tahap Bencana</b>", body_bold),
            Paragraph(_ms(incident.get("disasterLevel", "Level 2: State")), body_style),
            Paragraph("<b>Tahap Keparahan</b>", body_bold),
            Paragraph(_ms(incident.get("severity", "High")), body_style),
        ],
        [
            Paragraph("<b>Masa Kejadian</b>", body_bold),
            Paragraph(_fmt_myr(incident.get("occurredAt") or incident.get("occurred_at") or incident.get("timestamp")), body_style),
            Paragraph("<b>Indeks Keutamaan AI</b>", body_bold),
            Paragraph(f"{incident.get('aiPriorityScore', 50)}/100", body_style),
        ],
        [
            Paragraph("<b>Sumber Laporan</b>", body_bold),
            Paragraph(_ms(incident.get("source", "NDCC Telemetry")), body_style),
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
        [Paragraph("Jumlah Kematian", body_style), Paragraph(f"{incident.get('casualtiesCount', 0)} kes", body_bold), Paragraph("Disahkan KKM / PDRM", body_style)],
        [Paragraph("Kerosakan Infrastruktur", body_style), Paragraph(_ms(incident.get("infrastructureDamage", "None")), body_bold), Paragraph("Jalan perhubungan & utiliti awam", body_style)],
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
    elements.append(Paragraph(_md_to_pdf(incident.get("description")) or "Tiada maklumat tambahan.", body_style))

    # 5. Assigned Response Units & Missions
    elements.append(Paragraph("3. Status Kerahan Pasukan Penyelamat (SAR)", section_h2))
    if assigned_teams:
        team_data = [[Paragraph("Pasukan", th_white), Paragraph("Agensi", th_white), Paragraph("Anggota", th_white), Paragraph("Komander", th_white), Paragraph("Status", th_white)]]
        for t in assigned_teams:
            team_data.append([
                Paragraph(t.get("name", ""), body_style),
                Paragraph(t.get("agency", ""), body_style),
                Paragraph(f"{t.get('personnel_count', 0)} orang", body_style),
                Paragraph(t.get("commander", ""), body_style),
                Paragraph(_ms(t.get("status")), body_bold),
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



# ─── National Situation Report (all active incidents) ─────────────────────────
# Read-only: built from the database and live feeds when it is downloaded, and
# never stored. JKM relief-centre figures are live ("as at" the report time), so
# there is no "change since the last report".

_ACTIVE_INCIDENT = ("Verified", "Responding")
_OPEN_SOS = ("Pending", "Acknowledged", "Dispatched")
_REPORT_SLOTS = (0, 8, 12, 16, 20)


def _report_slot(now: Any) -> str:
    """The latest NDCC-style reporting slot at or before ``now`` (0000, 0800, 1200, 1600, 2000)."""
    return f"{max(h for h in _REPORT_SLOTS if h <= now.hour):02d}00"


def _state_title(raw: Any) -> str:
    words = [w.capitalize() if w.islower() else w for w in str(raw or "").split()]
    return " ".join("W.P." if w.lower() in ("w.p.", "wp") else w for w in words) or "Tidak direkod"


def national_sitrep_data() -> Dict[str, Any]:
    """Everything the national SITREP shows. Each live feed is None when it could not be read."""
    from app.services.base import require_supabase
    from app.services.intelligence import met_hazards, official_warnings, relief_centres
    from app.services.intelligence.official_warnings import _norm

    supabase = require_supabase()
    now = get_myr_now()

    def rows(table: str, columns: str) -> List[Dict[str, Any]]:
        return list(supabase.table(table).select(columns).execute().data or [])

    incidents = rows(
        "incidents",
        "display_id, title, state, district, disaster_level, severity, status, affected_population, "
        "casualties_count, occurred_at, disaster_types(name)",
    )
    active = [i for i in incidents if i.get("status") in _ACTIVE_INCIDENT]
    unverified = sum(1 for i in incidents if i.get("status") == "Unverified")
    missions = rows("missions", "status")
    teams = [t for t in rows("rescue_teams", "agency, status, is_active, personnel_count") if t.get("is_active")]
    sos = rows("assistance_requests", "status")
    predictions = (
        supabase.table("hazard_predictions")
        .select("hazard_type, state, district, hazard_score, projected_within_hours")
        .eq("is_current", True).eq("status", "active")
        .order("hazard_score", desc=True).limit(10).execute().data or []
    )

    centres = relief_centres.centres()
    try:
        warnings = official_warnings.active_warnings(now)
    except Exception as exc:  # noqa: BLE001 — shown as unavailable
        logger.warning("national SITREP: MET warnings unavailable: %s", exc)
        warnings = None
    watch = met_hazards.watch()

    # Per state: relief centres (JKM, live) beside deaths and affected people on active incidents.
    states: Dict[str, Dict[str, Any]] = {}

    def state_row(name: Any) -> Dict[str, Any]:
        return states.setdefault(_norm(name), {
            "state": _state_title(name), "districts": set(), "centres": 0, "families": 0, "victims": 0,
            "deaths": 0, "affected": 0, "incidents": 0,
        })

    for c in centres or []:
        s = state_row(c["state"])
        s["districts"].add(_norm(c.get("admin_district") or c["district"]))
        s["centres"] += 1
        s["families"] += c["families"]
        s["victims"] += c["victims"]
    for i in active:
        s = state_row(i.get("state"))
        s["incidents"] += 1
        s["deaths"] += int(i.get("casualties_count") or 0)
        s["affected"] += int(i.get("affected_population") or 0)
    state_rows = sorted(
        ({**s, "districts": len(s["districts"])} for s in states.values()),
        key=lambda s: (-s["victims"], -s["incidents"], s["state"]),
    )

    by_level: Dict[str, int] = {}
    for i in active:
        lvl = str(i.get("disaster_level") or "Belum ditetapkan")
        by_level[lvl] = by_level.get(lvl, 0) + 1

    agencies: Dict[str, Dict[str, int]] = {}
    for t in teams:
        a = agencies.setdefault(str(t.get("agency") or "-"), {"teams": 0, "deployed": 0, "personnel": 0})
        a["teams"] += 1
        a["personnel"] += int(t.get("personnel_count") or 0)
        if t.get("status") in ("Deployed", "En Route"):
            a["deployed"] += 1

    met_rows = None
    if warnings is not None:
        met_rows = [
            {"title": w["title"], "states": sorted({_state_title(s) for s, _d in w["areas"]}), "valid_to": w.get("valid_to")}
            for w in warnings
        ]

    return {
        "generated_at": now,
        "slot": _report_slot(now),
        "active_incidents": sorted(active, key=lambda i: (_norm(i.get("state")), str(i.get("district") or ""))),
        "unverified_incidents": unverified,
        "states_affected": len({_norm(i.get("state")) for i in active}),
        "districts_affected": len({(_norm(i.get("state")), _norm(i.get("district"))) for i in active}),
        "by_level": by_level,
        "deaths": sum(int(i.get("casualties_count") or 0) for i in active),
        "affected": sum(int(i.get("affected_population") or 0) for i in active),
        "state_rows": state_rows,
        "centres": None if centres is None else relief_centres.summarise(centres),
        "centre_districts": None if centres is None else sorted(
            relief_centres.by_district(centres), key=lambda r: (_norm(r["state"]), -r["victims"])),
        "missions_active": sum(1 for m in missions if m.get("status") in ("Pending", "In Progress")),
        "agencies": agencies,
        "sos": {s: sum(1 for r in sos if r.get("status") == s) for s in _OPEN_SOS},
        "predictions": predictions,
        "met_warnings": met_rows,
        "earthquakes": watch["earthquakes"],
        "heatwave": watch["heatwave"],
    }


def generate_national_sitrep_pdf() -> IO[bytes]:
    """National Situation Report: every verified or responding incident, relief
    centres by state and district (JKM, live), warnings in force and the response."""
    try:
        from reportlab.lib import colors
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
        from reportlab.lib.units import cm
        from reportlab.platypus import HRFlowable, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    except ImportError:
        raise HTTPException(status_code=500, detail="reportlab not installed. Run: uv add reportlab")

    try:
        d = national_sitrep_data()
    except HTTPException:
        raise
    except Exception as exc:
        logger.error(f"National SITREP data error: {exc}")
        raise HTTPException(status_code=500, detail=f"Failed to gather the situation report: {exc}")

    now = d["generated_at"]
    ref = f"VANGUARD/SITREP/{now.strftime('%Y%m%d')}/{d['slot']}"
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, rightMargin=1.5 * cm, leftMargin=1.5 * cm,
                            topMargin=1.6 * cm, bottomMargin=1.6 * cm, title=f"SITREP Nasional {d['slot']}")
    styles = getSampleStyleSheet()
    h_title = ParagraphStyle("NTitle", parent=styles["Heading1"], fontSize=13, leading=15,
                             textColor=colors.HexColor("#0f2942"), spaceAfter=2)
    h_sub = ParagraphStyle("NSub", parent=styles["Normal"], fontSize=9, fontName="Helvetica-Bold",
                           textColor=colors.HexColor("#475569"), leading=11)
    h_ref = ParagraphStyle("NRef", parent=styles["Normal"], fontSize=8, fontName="Helvetica-Bold",
                           textColor=colors.HexColor("#dc2626"), alignment=2)
    h2 = ParagraphStyle("NH2", parent=styles["Heading2"], fontSize=11, textColor=colors.HexColor("#1e3a8a"),
                        spaceBefore=12, spaceAfter=5, keepWithNext=1)
    body = ParagraphStyle("NBody", parent=styles["Normal"], fontSize=8.5, leading=11.5, textColor=colors.HexColor("#1e293b"))
    note = ParagraphStyle("NNote", parent=body, fontSize=7.5, textColor=colors.HexColor("#64748b"))
    cell = ParagraphStyle("NCell", parent=body, fontSize=8, leading=10)
    th = ParagraphStyle("NTh", parent=cell, fontName="Helvetica-Bold", textColor=colors.white)

    def table(headers: List[str], data: List[List[Any]], widths: List[float], total: bool = False) -> Any:
        t = Table([[Paragraph(h, th) for h in headers]] + [[Paragraph(str(c), cell) for c in r] for r in data],
                  colWidths=[w * cm for w in widths], repeatRows=1)
        style: List[Any] = [
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1e3a8a")),
            ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f8fafc")]),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
            ("LEFTPADDING", (0, 0), (-1, -1), 5),
        ]
        if total:
            style.append(("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#e2e8f0")))
        t.setStyle(TableStyle(style))
        return t

    def n(v: Any) -> str:
        return f"{int(v or 0):,}"

    def unavailable(source: str) -> Any:
        return Paragraph(f"<i>{source} tidak dapat dicapai semasa laporan ini dijana (tidak diketahui, bukan sifar).</i>", note)

    el: List[Any] = []
    head = Table([[
        Paragraph("AGENSI PENGURUSAN BENCANA NEGARA (NADMA)<br/><font size=8 color='#475569'>"
                  "JABATAN PERDANA MENTERI · MALAYSIA</font>", h_title),
        Paragraph(f"<b>TERHAD / RESTRICTED</b><br/><font color='#64748b'>REF: {ref}</font><br/>"
                  f"<font color='#64748b'>SETAKAT: {now.strftime('%d/%m/%Y %H:%M')} MYT</font>", h_ref),
    ]], colWidths=[12.0 * cm, 6.0 * cm])
    head.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP")]))
    el += [head, HRFlowable(width="100%", thickness=2, color=colors.HexColor("#0f2942"), spaceAfter=8)]
    el.append(Paragraph("<b>LAPORAN SITUASI BENCANA SELURUH NEGARA (SITREP)</b>", h_title))
    el.append(Paragraph(f"National Disaster Situation Report · Slot {d['slot']} · {now.strftime('%A, %d %B %Y')}", h_sub))
    el.append(Spacer(1, 8))

    # 1. Summary
    centres = d["centres"]
    level_text = ", ".join(f"{k}: {v}" for k, v in sorted(d["by_level"].items())) or "Tiada"
    kpis = [
        ("Insiden aktif (disahkan)", n(len(d["active_incidents"])), "Negeri / daerah terjejas",
         f"{d['states_affected']} / {d['districts_affected']}"),
        ("Mangsa di PPS (JKM)", n(centres["victims"]) if centres else "n/a", "Keluarga di PPS (JKM)",
         n(centres["families"]) if centres else "n/a"),
        ("PPS dibuka", n(centres["open"]) if centres else "n/a", "Kematian (insiden aktif)", n(d["deaths"])),
        ("Penduduk terjejas (dilaporkan)", n(d["affected"]), "Laporan belum disahkan", n(d["unverified_incidents"])),
    ]
    k = Table([[Paragraph(f"<b>{a}</b>", cell), Paragraph(b, cell), Paragraph(f"<b>{c}</b>", cell), Paragraph(e, cell)]
               for a, b, c, e in kpis], colWidths=[5.0 * cm, 4.0 * cm, 5.0 * cm, 4.0 * cm])
    k.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#f8fafc")),
                           ("BOX", (0, 0), (-1, -1), 0.6, colors.HexColor("#cbd5e1")),
                           ("INNERGRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#e2e8f0")),
                           ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4)]))
    el += [Paragraph("1. Ringkasan Situasi (Summary)", h2), k, Spacer(1, 3),
           Paragraph(f"Tahap bencana insiden aktif: {level_text}.", note)]

    # 2. Relief centres by state (the layout NADMA uses for its state table)
    el.append(Paragraph("2. Pusat Pemindahan Sementara (PPS) Mengikut Negeri", h2))
    if centres is None:
        el.append(unavailable("JKM InfoBencana"))
    # Only states with a centre open; deaths elsewhere are in the summary and the incident list.
    state_rows = [s for s in d["state_rows"] if s["centres"]]
    if state_rows:
        total_v = sum(s["victims"] for s in state_rows)
        data: List[List[Any]] = []
        for idx, s in enumerate(state_rows, 1):
            share = f" ({s['victims'] / total_v * 100:.1f}%)" if total_v and s["victims"] else ""
            data.append([idx, s["state"], n(s["districts"]), n(s["centres"]), n(s["families"]),
                         n(s["victims"]) + share, n(s["deaths"])])
        data.append(["", "<b>JUMLAH</b>", n(sum(s["districts"] for s in state_rows)), n(sum(s["centres"] for s in state_rows)),
                     n(sum(s["families"] for s in state_rows)), n(total_v), n(sum(s["deaths"] for s in state_rows))])
        el.append(table(["Bil.", "Negeri", "Daerah (PPS)", "PPS", "Keluarga", "Mangsa", "Kematian"],
                        data, [1.0, 4.2, 2.3, 1.8, 2.4, 3.6, 2.7], total=True))
        el.append(Spacer(1, 3))
        el.append(Paragraph("Hanya negeri dengan PPS dibuka disenaraikan. Sumber: PPS, keluarga dan mangsa daripada JKM "
                            "InfoBencana (langsung, setakat masa laporan). Kematian daripada insiden aktif dalam Vanguard; "
                            "jumlah kematian seluruh negara ada dalam Ringkasan.", note))
    elif centres is not None:
        el.append(Paragraph(f"Tiada PPS dibuka setakat {now.strftime('%d/%m/%Y %H:%M')} MYT.", body))

    if d["centre_districts"]:
        el.append(Paragraph("2a. PPS Mengikut Daerah", h2))
        el.append(table(["Negeri", "Daerah", "PPS", "Keluarga", "Mangsa", "Hampir penuh"],
                        [[_state_title(r["state"]), r["district"], n(r["open"]), n(r["families"]), n(r["victims"]),
                          n(r["nearly_full"])] for r in d["centre_districts"]],
                        [3.6, 4.4, 1.8, 2.6, 2.6, 3.0]))

    # 3. Active incidents
    el.append(Paragraph("3. Insiden Aktif (Active Incidents)", h2))
    inc = d["active_incidents"]
    if inc:
        def kind(i: Dict[str, Any]) -> str:
            t = i.get("disaster_types")
            return (t.get("name") if isinstance(t, dict) else None) or "-"

        el.append(table(
            ["ID", "Jenis", "Daerah, Negeri", "Tahap", "Status", "Terjejas", "Kematian"],
            [[i.get("display_id") or "-", kind(i), f"{i.get('district') or '-'}, {_state_title(i.get('state'))}",
              str(i.get("disaster_level") or "-"), i.get("status") or "-", n(i.get("affected_population")),
              n(i.get("casualties_count"))] for i in inc],
            [2.6, 2.3, 4.2, 2.9, 2.0, 2.0, 2.0]))
    else:
        el.append(Paragraph("Tiada insiden aktif yang disahkan.", body))

    # 4. Warnings in force
    el.append(Paragraph("4. Amaran Berkuat Kuasa (Warnings in Force)", h2))
    if d["met_warnings"] is None:
        el.append(unavailable("Amaran MET Malaysia"))
    elif d["met_warnings"]:
        el.append(table(["Amaran MET Malaysia", "Negeri", "Sah hingga"],
                        [[w["title"], ", ".join(w["states"]) or "-", str(w.get("valid_to") or "-").replace("T", " ")[:16]]
                         for w in d["met_warnings"]], [7.0, 7.4, 3.6]))
    else:
        el.append(Paragraph("Tiada amaran cuaca MET berkuat kuasa.", body))

    if d["predictions"]:
        def when(p: Dict[str, Any]) -> str:
            h = p.get("projected_within_hours")
            return "-" if h is None else ("Sekarang" if float(h) == 0 else f"~{h} jam")

        el.append(Spacer(1, 4))
        el.append(table(["Amaran awal Vanguard (ramalan)", "Daerah, Negeri", "Skor", "Jangkaan"],
                        [[p.get("hazard_type") or "-", f"{p.get('district') or '-'}, {_state_title(p.get('state'))}",
                          "-" if p.get("hazard_score") is None else p["hazard_score"], when(p)] for p in d["predictions"]],
                        [5.0, 7.0, 2.0, 4.0]))
        el.append(Paragraph("Amaran awal ialah ramalan Vanguard, bukan insiden yang disahkan.", note))

    heat = d["heatwave"]
    el.append(Spacer(1, 4))
    if not heat.get("available"):
        el.append(unavailable("Status cuaca panas"))
    elif heat["districts"]:
        el.append(table(["Cuaca panas (kriteria MET)", "Daerah, Negeri", "Suhu maks. tertinggi"],
                        [[f"Tahap {r['level']}: {r['level_name']}", f"{r['district']}, {_state_title(r['state'])}",
                          f"{r['peak_c']} °C"] for r in heat["districts"]], [6.0, 8.0, 4.0]))
    else:
        hottest = heat.get("hottest") or {}
        tail = f"; tertinggi {hottest['peak_c']} °C di {hottest.get('district')}." if hottest.get("peak_c") else "."
        el.append(Paragraph("Cuaca panas: tiada daerah mencapai tahap Waspada (35 °C, 3 hari berturut-turut)" + tail, body))
    if heat.get("available"):
        el.append(Paragraph("Status cuaca panas dikira daripada suhu maksimum ramalan Open-Meteo di pusat daerah "
                            "menggunakan kriteria MET; ia bukan status rasmi MET.", note))

    eq = d["earthquakes"]
    el.append(Spacer(1, 4))
    if not eq.get("available"):
        el.append(unavailable("Suapan gempa bumi MET"))
    else:
        near = [q for q in eq["events"] if q["near_malaysia"] or q["threat"]]
        if near:
            el.append(table(["Gempa bumi (MET)", "Lokasi", "Jarak dari Malaysia", "Status"],
                            [[f"M{q['magnitude']} · {str(q['time']).replace('T', ' ')[:16]}", q["location"] or "-",
                              f"{n(q['distance_km'])} km {q['nearest_malaysian_town'] or ''}" if q["distance_km"] is not None else "-",
                              q["status"] or "-"] for q in near], [4.2, 5.0, 5.8, 3.0]))
        else:
            el.append(Paragraph(f"Gempa bumi: {eq['count']} kejadian dalam {eq['days']} hari lepas, tiada dalam "
                                f"{int(eq['near_km'])} km dari Malaysia dan tiada amaran tsunami (MET Malaysia).", body))

    # 5. Response
    el.append(Paragraph("5. Tindakan Respons (Response)", h2))
    sos = d["sos"]
    el.append(Paragraph(f"Misi aktif: <b>{n(d['missions_active'])}</b> · Permintaan SOS terbuka: belum diambil tindakan "
                        f"<b>{n(sos['Pending'])}</b>, diakui <b>{n(sos['Acknowledged'])}</b>, pasukan dihantar "
                        f"<b>{n(sos['Dispatched'])}</b>.", body))
    if d["agencies"]:
        el.append(Spacer(1, 4))
        el.append(table(["Agensi", "Pasukan", "Dikerah / dalam perjalanan", "Anggota"],
                        [[a, n(v["teams"]), n(v["deployed"]), n(v["personnel"])] for a, v in sorted(d["agencies"].items())],
                        [4.5, 4.0, 5.5, 4.0]))

    el.append(Spacer(1, 14))
    sig = Table([[
        Paragraph("<b>Disediakan Oleh:</b><br/>Pusat Kawalan Operasi Bencana (PKOB)<br/>"
                  "Agensi Pengurusan Bencana Negara (NADMA)", body),
        Paragraph("<b>Disahkan Oleh:</b><br/><br/><br/>_____________________________<br/>"
                  "<font size='8' color='#64748b'>Nama &amp; Cop Rasmi</font>", body),
    ]], colWidths=[10.0 * cm, 8.0 * cm])
    sig.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP")]))
    el.append(sig)
    el.append(Paragraph(f"Dijana oleh Vanguard pada {now.strftime('%d/%m/%Y %H:%M')} MYT daripada data langsung; "
                        "laporan ini tidak disimpan.", note))

    doc.build(el)
    buf.seek(0)
    return buf
