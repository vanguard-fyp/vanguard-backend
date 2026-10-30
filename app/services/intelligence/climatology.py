"""Local climate history per district: how unusual a forecast is *for that place*.

Fixed thresholds (60 mm/day is "heavy") mean very different things in Kelantan's
monsoon and on the west coast. Here each district gets its own lines, from
decades of measured data:

* **Rain** — ERA5 reanalysis daily rainfall 1995–2024 (Open-Meteo Historical
  API). From the yearly maxima of 1-day and 3-day rain, a Gumbel fit gives the
  amount reached once every 2, 5 and 10 years. For drought, the driest 10 % of
  30-day totals for each calendar month.
* **River** — GloFAS reanalysis daily river flow 2000–2024 (Open-Meteo Flood
  API) at the district's main river: of 12 points spread inside the district
  boundary, the cell with the highest median flow (one year of flow decides; the
  centre's nearest cell is often a minor stream). The 2- and 5-year flood flows
  (GloFAS's own alert levels) and the median flow for each calendar month. The
  forecast scan reads the river at the same cell (``river_point``).

Only those summary numbers are kept (well under 1 KB per district): in memory,
and in a small JSON file (``.cache/climatology.json``) so a restart does not
fetch again. The raw history is never stored. Districts are fetched on demand,
a few per scan, and refreshed after ``MAX_AGE_DAYS``. When a district has no
summary yet, callers fall back to the fixed thresholds and say so.
"""

from __future__ import annotations

import json
import math
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from statistics import mean, median, pstdev
from typing import Any

import httpx

from app.core.logger import logger

VERSION = 2  # v2: river read at the main river, not the centre
RAIN_YEARS = (1995, 2024)  # 30 complete years
RIVER_YEARS = (2000, 2024)
MAX_AGE_DAYS = 30
FETCH_BUDGET_PER_SCAN = 12  # new districts per scan, so a scan never waits on dozens of downloads
TIMEOUT_SECONDS = 40.0
CACHE_FILE = Path(__file__).resolve().parents[3] / ".cache" / "climatology.json"
ARCHIVE_URL = "https://archive-api.open-meteo.com/v1/archive"
FLOOD_URL = "https://flood-api.open-meteo.com/v1/flood"
EULER = 0.5772156649
RIVER_CANDIDATES = 12
RIVER_PICK_YEAR = 2022  # one year of flow is enough to tell the main river from side streams

_lock = threading.Lock()
_store: dict[str, dict[str, Any]] = {}
_loaded = False


# ---------------------------------------------------------------------------
# Statistics (pure)
# ---------------------------------------------------------------------------
def gumbel(annual_maxima: list[float]) -> tuple[float, float] | None:
    """(location, scale) of a Gumbel fit by moments; None for too few years."""
    if len(annual_maxima) < 10:
        return None
    beta = math.sqrt(6) * pstdev(annual_maxima) / math.pi
    if beta <= 0:
        return None
    return mean(annual_maxima) - EULER * beta, beta


def return_level(fit: tuple[float, float], years: float) -> float:
    """Amount reached on average once every ``years`` years."""
    mu, beta = fit
    return mu - beta * math.log(-math.log(1 - 1 / years))


def return_period(fit: tuple[float, float], value: float) -> float:
    """Average years between events at least this large (capped at 1000)."""
    mu, beta = fit
    p = 1 - math.exp(-math.exp(-(value - mu) / beta))
    return 1000.0 if p <= 0.001 else round(1 / p, 1)


def _by_year(times: list[str], values: list[float | None], window: int) -> dict[int, float]:
    """Largest ``window``-day total in each year."""
    best: dict[int, float] = {}
    run: list[float] = []
    for t, v in zip(times, values, strict=False):
        run.append(v or 0.0)
        if len(run) > window:
            run.pop(0)
        if v is None or len(run) < window:
            continue
        year = int(t[:4])
        best[year] = max(best.get(year, 0.0), sum(run))
    return best


def summarise_rain(times: list[str], rain: list[float | None]) -> dict[str, Any] | None:
    fit1 = gumbel(list(_by_year(times, rain, 1).values()))
    fit3 = gumbel(list(_by_year(times, rain, 3).values()))
    if fit1 is None or fit3 is None:
        return None
    # Driest 10 % of 30-day totals, per calendar month of the period's end.
    totals: dict[int, list[float]] = {m: [] for m in range(1, 13)}
    run: list[float] = []
    for t, v in zip(times, rain, strict=False):
        run.append(v or 0.0)
        if len(run) > 30:
            run.pop(0)
        if len(run) == 30:
            totals[int(t[5:7])].append(sum(run))
    dry_p10 = {str(m): round(sorted(v)[len(v) // 10], 1) for m, v in totals.items() if len(v) >= 100}
    return {
        "rain_1d_fit": [round(fit1[0], 3), round(fit1[1], 3)],
        "rain_3d_fit": [round(fit3[0], 3), round(fit3[1], 3)],
        "rain_1d_rp2": round(return_level(fit1, 2), 1),
        "rain_1d_rp5": round(return_level(fit1, 5), 1),
        "rain_1d_rp10": round(return_level(fit1, 10), 1),
        "rain_3d_rp2": round(return_level(fit3, 2), 1),
        "rain_30d_dry_p10_by_month": dry_p10,
    }


def summarise_river(times: list[str], flow: list[float | None]) -> dict[str, Any] | None:
    fit = gumbel(list(_by_year(times, flow, 1).values()))
    monthly: dict[int, list[float]] = {m: [] for m in range(1, 13)}
    for t, v in zip(times, flow, strict=False):
        if v is not None:
            monthly[int(t[5:7])].append(v)
    if fit is None:
        return None
    return {
        "river_fit": [round(fit[0], 3), round(fit[1], 3)],
        "river_rp2_m3s": round(return_level(fit, 2), 2),
        "river_rp5_m3s": round(return_level(fit, 5), 2),
        "river_median_by_month": {str(m): round(median(v), 2) for m, v in monthly.items() if v},
    }


# ---------------------------------------------------------------------------
# Storage (memory + small JSON file)
# ---------------------------------------------------------------------------
def _load() -> None:
    global _loaded
    if _loaded:
        return
    _loaded = True
    try:
        data = json.loads(CACHE_FILE.read_text(encoding="utf-8"))
        if data.get("version") == VERSION:
            _store.update(data.get("districts") or {})
    except FileNotFoundError:
        pass
    except Exception as exc:  # noqa: BLE001 — a bad file is rebuilt, never fatal
        logger.warning("climatology cache unreadable, rebuilding: %s", exc)


def _save() -> None:
    try:
        CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = CACHE_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps({"version": VERSION, "districts": _store}, separators=(",", ":")), encoding="utf-8")
        tmp.replace(CACHE_FILE)
    except Exception as exc:  # noqa: BLE001
        logger.warning("climatology cache not saved: %s", exc)


def _fresh(entry: dict[str, Any] | None) -> bool:
    return bool(entry) and time.time() - float(entry.get("fetched_at", 0)) < MAX_AGE_DAYS * 86400


def get(area_id: Any) -> dict[str, Any] | None:
    """The district's summary, or None when it has not been fetched yet."""
    with _lock:
        _load()
        entry = _store.get(str(area_id))
    return entry if entry and (entry.get("rain") or entry.get("river")) else None


# ---------------------------------------------------------------------------
# Fetching
# ---------------------------------------------------------------------------
def _daily(url: str, params: dict[str, Any], key: str) -> tuple[list[str], list[float | None]] | None:
    try:
        r = httpx.get(url, params=params, timeout=TIMEOUT_SECONDS)
        r.raise_for_status()
        daily = r.json().get("daily") or {}
        times, values = daily.get("time") or [], daily.get(key) or []
        return (times, values) if times and any(v is not None for v in values) else None
    except Exception as exc:  # noqa: BLE001
        logger.warning("climatology fetch failed (%s): %s", url, exc)
        return None


def find_main_river(area: dict[str, Any]) -> tuple[float, float] | None:
    """The district's main river cell: of up to RIVER_CANDIDATES points inside its
    boundary, the one with the highest median flow over RIVER_PICK_YEAR (one batched
    request). None without a boundary or when the request fails (the centre is used)."""
    from app.services.geo.administrative_area_service import sample_points

    points = sample_points(area, RIVER_CANDIDATES)
    if len(points) < 2:
        return None
    try:
        r = httpx.get(FLOOD_URL, params={
            "latitude": ",".join(str(p[0]) for p in points), "longitude": ",".join(str(p[1]) for p in points),
            "daily": "river_discharge", "cell_selection": "nearest",
            "start_date": f"{RIVER_PICK_YEAR}-01-01", "end_date": f"{RIVER_PICK_YEAR}-12-31",
        }, timeout=TIMEOUT_SECONDS)
        r.raise_for_status()
        body = r.json()
        body = body if isinstance(body, list) else [body]
    except Exception as exc:  # noqa: BLE001
        logger.warning("climatology: main river search failed for %s: %s", area.get("district"), exc)
        return None
    medians = []
    for b in body:
        flows = sorted(v for v in ((b.get("daily") or {}).get("river_discharge") or []) if v is not None)
        medians.append(flows[len(flows) // 2] if flows else 0.0)
    if len(medians) != len(points) or max(medians) <= 0:
        return None
    return points[max(range(len(points)), key=medians.__getitem__)]


def fetch_summary(lat: float, lng: float, river_point: tuple[float, float] | None = None) -> dict[str, Any] | None:
    """Download one district's history, keep only its summary. None if both sources failed.
    Rain is read at (lat, lng); the river at ``river_point`` when given (its main river)."""
    rain = _daily(ARCHIVE_URL, {
        "latitude": lat, "longitude": lng, "daily": "precipitation_sum", "timezone": "Asia/Kuala_Lumpur",
        "start_date": f"{RAIN_YEARS[0]}-01-01", "end_date": f"{RAIN_YEARS[1]}-12-31",
    }, "precipitation_sum")
    rlat, rlng = river_point or (lat, lng)
    river = _daily(FLOOD_URL, {
        "latitude": rlat, "longitude": rlng, "daily": "river_discharge", "cell_selection": "nearest",
        "start_date": f"{RIVER_YEARS[0]}-01-01", "end_date": f"{RIVER_YEARS[1]}-12-31",
    }, "river_discharge")
    summary = {
        "rain": summarise_rain(*rain) if rain else None,
        "river": summarise_river(*river) if river else None,
    }
    if not summary["rain"] and not summary["river"]:
        return None
    return {**summary, "fetched_at": time.time(),
            "river_point": [rlat, rlng] if river_point and summary["river"] else None,
            "sources": {"rain": f"ERA5 {RAIN_YEARS[0]}-{RAIN_YEARS[1]}", "river": f"GloFAS {RIVER_YEARS[0]}-{RIVER_YEARS[1]}"}}


def ensure(areas: list[dict[str, Any]], budget: int = FETCH_BUDGET_PER_SCAN) -> int:
    """Fetch summaries for up to ``budget`` of these districts that have none (or a stale one).
    Returns how many were fetched. Never raises."""
    with _lock:
        _load()
        todo = [a for a in areas if not _fresh(_store.get(str(a.get("id"))))][:budget]
    if not todo:
        return 0

    def one(area: dict[str, Any]) -> tuple[str, dict[str, Any] | None]:
        main = find_main_river(area)
        return str(area.get("id")), fetch_summary(float(area["centroid_lat"]), float(area["centroid_lng"]), main)

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(one, todo))
    fetched = 0
    with _lock:
        for area_id, summary in results:
            if summary:
                _store[area_id] = summary
                fetched += 1
        if fetched:
            _save()
    return fetched


def river_point(area_id: Any) -> tuple[float, float] | None:
    """Where the district's river line was measured (its main river), if known."""
    point = (get(area_id) or {}).get("river_point")
    return (float(point[0]), float(point[1])) if point else None


def rain_reference(area: dict[str, Any] | None) -> tuple[float, str | None]:
    """Heavy rain for this district: (mm in 24 h, basis note).

    The rain reached once every 2 years there (fetched on demand for this one
    district); the fixed RAINFALL_HEAVY_MM_24H setting when no history is
    available, with basis None so callers can say the national line was used."""
    from app.services.system.settings_service import setting

    if area and area.get("id") is not None and area.get("centroid_lat") is not None and area.get("centroid_lng") is not None:
        try:
            ensure([area], budget=1)
        except Exception as exc:  # noqa: BLE001 — the fixed line is the fallback
            logger.warning("climatology: %s unavailable: %s", area.get("district"), exc)
        rain = (get(area.get("id")) or {}).get("rain")
        if rain:
            return float(rain["rain_1d_rp2"]), f"rain reached once every 2 years in {area.get('district')} (ERA5 {RAIN_YEARS[0]}-{RAIN_YEARS[1]})"
    return float(setting("RAINFALL_HEAVY_MM_24H")), None


__all__ = ["ensure", "fetch_summary", "find_main_river", "get", "gumbel", "rain_reference", "return_level",
           "return_period", "river_point",
           "summarise_rain", "summarise_river"]
