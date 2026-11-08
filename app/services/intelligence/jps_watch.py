"""Observed flood conditions from JPS gauges (publicinfobanjir.water.gov.my).

The forecast watch only sees what a global model forecasts at each district
centre, and those models miss short local storms (KL's evening downpours).
This watch reads what JPS stations measure now:

* **River level** against the station's own JPS thresholds
  (Normal / Alert / Warning / Danger). Alert or above at any station raises an
  ``observed_flood`` prediction for its state.
* **Rain gauges**: 30 mm or more in the last hour raises ``observed_flash_flood``;
  rain since midnight at or above the heavy-rain setting adds to the flood case.

Readings that are older than ``STALE_HOURS``, zero/negative (sensor fault) or
the -9999 "no data" marker are ignored, never treated as dry or normal. JPS
has no live API (data.gov.my's flood-warning feed stopped updating in Feb 2024),
so its tables are parsed as published. The site has moved these pages more than
once, so each table has more than one known address, tried in order. A state
that cannot be read is reported unavailable (its predictions are not expired). A
page that loads but no longer has the expected table (columns, timestamps) is
a format change, not "all normal": it is reported as such (``format_notes``)
so a site redesign cannot silently clear river warnings.
"""

from __future__ import annotations

import html
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import quote

from app.core.logger import logger
from app.services.system.settings_service import setting

MODEL = "jps-observed-v1"
BASE = "https://publicinfobanjir.water.gov.my"
# Known addresses of each per-state table, newest first ({code} = JPS state code,
# {state} = name). The first is what the public pages load as of Nov 2026.
WATER_LEVEL_URLS = (
    BASE + "/aras-air/data-paras-air/aras-air-data/?state={code}&district=ALL&station=ALL&lang=en",
    BASE + "/waterleveldata/{state}",
)
RAINFALL_URLS = (
    BASE + "/wp-content/themes/shapely/agency/searchresultrainfall.php"
           "?state={code}&district=ALL&station=ALL&loginStatus=0&language=en",
    BASE + "/rainfalldata/{state}",
)
FAILED_RETRY_SECONDS = 2 * 60  # when every state failed, wait a little before retrying
REFRESH_SECONDS = 10 * 60  # stations report every 15 min; do not hammer the public site
STALE_HOURS = 3.0
FLASH_BURST_MM_H = 30.0  # same planning line as the forecast watch
TIMEOUT_SECONDS = 25
MYT = timezone(timedelta(hours=8))

# JPS state code → words that identify our canonical state name.
STATES = {
    "PLS": "perlis", "KDH": "kedah", "PNG": "pulau pinang", "PRK": "perak", "SEL": "selangor",
    "WLH": "kuala lumpur", "PTJ": "putrajaya", "NSN": "negeri sembilan", "MLK": "melaka",
    "JHR": "johor", "PHG": "pahang", "TRG": "terengganu", "KEL": "kelantan", "SRK": "sarawak", "SAB": "sabah",
    "WLP": "labuan",
}
# JPS state code → the state name used in the site's page URLs. Putrajaya has
# no page of its own (its gauges are listed under Kuala Lumpur).
JPS_PAGE = {
    "PLS": "Perlis", "KDH": "Kedah", "PNG": "Pulau Pinang", "PRK": "Perak", "SEL": "Selangor",
    "WLH": "Wilayah Persekutuan Kuala Lumpur", "NSN": "Negeri Sembilan", "MLK": "Melaka",
    "JHR": "Johor", "PHG": "Pahang", "TRG": "Terengganu", "KEL": "Kelantan", "SRK": "Sarawak", "SAB": "Sabah",
    "WLP": "Wilayah Persekutuan Labuan",
}
LEVELS = ("ALERT", "WARNING", "DANGER")
LEVEL_INTENSITY = {"ALERT": 1.0, "WARNING": 1.5, "DANGER": 2.0}

class FormatChanged(ValueError):
    """The page loaded but its table no longer matches the parser."""


_lock = threading.Lock()
_cache: dict[str, Any] = {"at": 0.0, "data": None}


def clear_cache() -> None:
    with _lock:
        _cache.update(at=0.0, data=None)


# ---------------------------------------------------------------------------
# Parsing (pure)
# ---------------------------------------------------------------------------
def _cell(raw: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", "", raw)).strip()


def _table_rows(page: str) -> list[list[str]]:
    """Data rows of a JPS result table.

    Older pages did not always close rows, so cells are grouped from each
    row's "No" cell. Current pages use ordinary ``<tr>`` rows. Commented-out
    cells (the site leaves some in) are dropped first so columns stay aligned.
    """
    page = re.sub(r"<!--.*?-->", "", page, flags=re.S)
    start = page.find("<tbody")
    body = page[start:] if start >= 0 else page
    end = body.find("</tbody>")
    if end >= 0:
        body = body[:end]

    if re.search(r"<td[^>]*data-th=['\"]No['\"]", body):
        rows: list[list[str]] = []
        current: list[str] | None = None
        for attr, raw in re.findall(r"<td([^>]*)>(.*?)(?=<td|</tr|</tbody|</table|$)", body, flags=re.S):
            if re.search(r"data-th=['\"]No['\"]", attr):
                current = []
                rows.append(current)
            if current is not None:
                current.append(_cell(raw))
        return rows

    return [
        [_cell(raw) for raw in re.findall(r"<td[^>]*>(.*?)(?=<td|</tr|$)", tr, flags=re.S)]
        for tr in re.findall(r"<tr[^>]*>(.*?)(?=<tr|$)", body, flags=re.S)
        if "<td" in tr
    ]


def _num(text: str) -> float | None:
    try:
        value = float(text.replace(",", ""))
    except (AttributeError, ValueError):
        return None
    return None if value <= -999 else value


def _when(text: str) -> datetime | None:
    for fmt in ("%d/%m/%Y %H:%M:%S", "%d/%m/%Y %H:%M"):
        try:
            return datetime.strptime(text.strip(), fmt).replace(tzinfo=MYT)
        except ValueError:
            continue
    return None


def _district(text: str) -> str:
    return re.sub(r"\s*\(.*?\)\s*", "", text or "").strip()


def indicator(level: float, alert: float | None, warning: float | None, danger: float | None) -> str:
    if danger is not None and level >= danger:
        return "DANGER"
    if warning is not None and level >= warning:
        return "WARNING"
    if alert is not None and level >= alert:
        return "ALERT"
    return "NORMAL"


def _check_layout(rows: list[list[str]], min_cells: int, when_col: int, what: str) -> None:
    """Raise FormatChanged unless some row has the expected columns and a JPS timestamp.
    Checked before any reading is filtered, so stale or faulty stations stay valid."""
    if not any(len(r) >= min_cells and _when(r[when_col]) for r in rows):
        raise FormatChanged(f"{what} table not recognised ({len(rows)} rows)")


def parse_water_levels(page: str, now: datetime) -> list[dict[str, Any]]:
    """Usable river-level readings: fresh, positive, with an Alert threshold."""
    out: list[dict[str, Any]] = []
    rows = _table_rows(page)
    _check_layout(rows, 12, 6, "water level")
    for r in rows:
        if len(r) < 12:
            continue
        when, level = _when(r[6]), _num(r[7])
        alert, warning, danger = _num(r[9]), _num(r[10]), _num(r[11])
        if when is None or level is None or level <= 0 or alert is None:
            continue
        age_h = (now - when).total_seconds() / 3600
        if age_h > STALE_HOURS or age_h < -1:
            continue
        out.append({
            "station_id": r[1], "station": r[2], "district": _district(r[3]), "river": r[5],
            "level_m": level, "normal_m": _num(r[8]), "alert_m": alert, "warning_m": warning, "danger_m": danger,
            "indicator": indicator(level, alert, warning, danger), "updated": when.isoformat(),
        })
    return out


def parse_rainfall(page: str, now: datetime) -> list[dict[str, Any]]:
    """Usable rain-gauge readings: rain since midnight and in the last hour."""
    out: list[dict[str, Any]] = []
    rows = _table_rows(page)
    _check_layout(rows, 7, 4, "rainfall")
    for r in rows:
        if len(r) < 7:
            continue
        when = _when(r[4])
        today, last_hour = _num(r[-2]), _num(r[-1])
        if when is None or (today is None and last_hour is None):
            continue
        age_h = (now - when).total_seconds() / 3600
        if age_h > STALE_HOURS or age_h < -1:
            continue
        out.append({"station_id": r[1], "station": r[2], "district": _district(r[3]),
                    "today_mm": today, "last_hour_mm": last_hour, "updated": when.isoformat()})
    return out


# ---------------------------------------------------------------------------
# Fetch (cached)
# ---------------------------------------------------------------------------
def _get(url: str) -> str:
    import httpx

    resp = httpx.get(url, timeout=TIMEOUT_SECONDS, follow_redirects=True,
                     headers={"User-Agent": "Vanguard-EOC/1.0 (disaster early warning; FYP)"})
    resp.raise_for_status()
    return resp.text


def _fetch_state(code: str) -> dict[str, Any]:
    now = datetime.now(MYT)
    out: dict[str, Any] = {"code": code, "levels": None, "rain": None, "format_changed": False}
    for key, urls, parse in (("levels", WATER_LEVEL_URLS, parse_water_levels), ("rain", RAINFALL_URLS, parse_rainfall)):
        changed: list[str] = []  # addresses that answered without the expected table, or are gone
        for url in urls:
            try:
                out[key] = parse(_get(url.format(code=code, state=quote(JPS_PAGE[code]))), now)
                break
            except FormatChanged as exc:
                changed.append(str(exc))
            except Exception as exc:  # noqa: BLE001 — try the next address, else that state is unavailable
                if getattr(getattr(exc, "response", None), "status_code", None) == 404:
                    changed.append(f"{url}: not found")
                else:
                    logger.warning("JPS %s unavailable for %s: %s", key, code, exc)
        if out[key] is None and len(changed) == len(urls):
            out["format_changed"] = True
            logger.error("JPS page format or address changed for %s (%s): %s; readings treated as unavailable",
                         code, key, "; ".join(changed))
    return out


def fetch_observations() -> dict[str, Any]:
    """{"states": [{code, levels, rain}], "fetched_at"} for every JPS state."""
    now = time.monotonic()
    with _lock:
        cached: dict[str, Any] | None = _cache["data"]
        if cached is not None and now - _cache["at"] < REFRESH_SECONDS:
            return cached
    with ThreadPoolExecutor(max_workers=4) as pool:
        states = list(pool.map(_fetch_state, JPS_PAGE))
    data = {"states": states, "fetched_at": datetime.now(MYT).isoformat()}
    ok = any(s["levels"] is not None or s["rain"] is not None for s in states)
    with _lock:
        _cache.update(at=now if ok else now - REFRESH_SECONDS + FAILED_RETRY_SECONDS, data=data)
    return data


def format_notes() -> dict[str, str]:
    """{"jps_gauges": "page format changed: Pahang, ..."} from the last fetch, or {}."""
    with _lock:
        data: dict[str, Any] | None = _cache["data"]
    changed = [JPS_PAGE[s["code"]] for s in (data or {}).get("states", []) if s.get("format_changed")]
    return {"jps_gauges": "page format changed: " + ", ".join(changed)} if changed else {}


# ---------------------------------------------------------------------------
# Candidates
# ---------------------------------------------------------------------------
def _areas_for(code: str, areas: list[dict[str, Any]]) -> list[dict[str, Any]]:
    from app.services.geo.administrative_area_service import _norm_name

    word = STATES[code]
    return [a for a in areas if word in _norm_name(a.get("state"))]


def _area_for(district: str, state_areas: list[dict[str, Any]], areas: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The station's district: in its JPS state, else (one-district states such as
    KL) that district, else the same name anywhere (e.g. Gombak stations filed under WPKL)."""
    from app.services.geo.administrative_area_service import _norm_name

    key = _norm_name(district)
    hit = next((a for a in state_areas if _norm_name(a.get("district")) == key), None)
    if hit is None and len(state_areas) == 1:
        hit = state_areas[0]
    return hit or next((a for a in areas if _norm_name(a.get("district")) == key), None)


def _candidate(kind: str, area: dict[str, Any], hits: list[dict[str, Any]], intensity: float, agreeing: int,
               signals: dict[str, Any], districts: list[Any], fetched_at: str) -> dict[str, Any]:
    from app.services.intelligence.forecast_watch import _score

    newest = max((h["updated"] for h in hits), default=None)
    fresh = newest is not None and (datetime.now(MYT) - datetime.fromisoformat(newest)).total_seconds() <= 3600
    hazard = "Flood" if kind == "flood" else "Flash Flood"
    source = "JPS river levels" if kind == "flood" else "JPS rain gauges"
    return {
        "prediction_key": f"observed_{kind}:{area['state']}",
        "hazard_type": hazard,
        "state": area["state"],
        "district": area.get("district"),
        "administrative_area_id": area.get("id"),
        "lat": float(area["centroid_lat"]) if area.get("centroid_lat") is not None else None,
        "lng": float(area["centroid_lng"]) if area.get("centroid_lng") is not None else None,
        "hazard_score": _score(intensity, agreeing),
        "confidence": min(90, 70 + (10 if agreeing >= 2 else 0) + (10 if fresh else 0)),
        "projected_within_hours": 0.0,  # measured now, not forecast
        "exposed_population": None,
        "signals": {**signals, "basis": "observed", "hazard_family": kind,
                    "intensity_vs_danger_line": round(intensity, 2), "districts_affected": districts,
                    "data_fetched_at": fetched_at, "model": MODEL},
        "evidence": [{"key": "jps_gauges", "source": f"{source} (publicinfobanjir.water.gov.my)", "status": "available"},
                     {"key": "administrative_area", "source": "administrative_areas", "status": "available"}],
        "uncertainty": ["Live JPS gauge readings. One station can be faulty: check the station on "
                        "publicinfobanjir.water.gov.my before acting."],
    }


def evaluate_state(code: str, levels: list[dict[str, Any]] | None, rain: list[dict[str, Any]] | None,
                   areas: list[dict[str, Any]], fetched_at: str) -> list[dict[str, Any]]:
    """Observed flood / flash-flood candidates for one JPS state. Pure."""
    state_areas = _areas_for(code, areas)
    if not state_areas:
        return []
    heavy = float(setting("RAINFALL_HEAVY_MM_24H"))
    out: list[dict[str, Any]] = []

    # Flood: river at Alert or above; heavy rain since midnight strengthens it.
    high = sorted((s for s in levels or [] if s["indicator"] in LEVELS),
                  key=lambda s: (-LEVEL_INTENSITY[s["indicator"]], -(s["level_m"] - s["alert_m"])))
    soaked = sorted((g for g in rain or [] if (g["today_mm"] or 0) >= heavy), key=lambda g: -(g["today_mm"] or 0))
    if high:
        worst = high[0]
        area = _area_for(worst["district"], state_areas, areas)
        if area is not None:
            intensity = LEVEL_INTENSITY[worst["indicator"]]
            terms = [intensity] + ([(soaked[0]["today_mm"] or 0) / heavy] if soaked else [])
            agreeing = (2 if len(high) >= 2 else 1) + (1 if soaked else 0)
            out.append(_candidate("flood", area, high, max(terms), agreeing, {
                "stations_at_alert": len(high),
                "worst_station": worst["station"], "worst_river": worst["river"],
                "worst_indicator": worst["indicator"], "river_level_m": worst["level_m"],
                "alert_level_m": worst["alert_m"], "danger_level_m": worst["danger_m"],
                "gauge_rain_today_mm": soaked[0]["today_mm"] if soaked else None,
                "stations": [{k: s[k] for k in ("station", "river", "level_m", "alert_m", "danger_m", "indicator", "updated")}
                             for s in high[:5]],
            }, sorted({s["district"] for s in high}), fetched_at))

    # Flash flood: a cloudburst measured at a gauge in the last hour.
    bursts = sorted((g for g in rain or [] if (g["last_hour_mm"] or 0) >= FLASH_BURST_MM_H),
                    key=lambda g: -(g["last_hour_mm"] or 0))
    if bursts:
        worst = bursts[0]
        area = _area_for(worst["district"], state_areas, areas)
        if area is not None:
            out.append(_candidate("flash_flood", area, bursts, (worst["last_hour_mm"] or 0) / FLASH_BURST_MM_H,
                                  2 if len(bursts) >= 2 else 1, {
                                      "gauges_over_burst": len(bursts), "worst_station": worst["station"],
                                      "gauge_rain_last_hour_mm": worst["last_hour_mm"],
                                      "gauge_rain_today_mm": worst["today_mm"],
                                  }, sorted({g["district"] for g in bursts}), fetched_at))
    return out


def compute_observed_candidates() -> tuple[list[dict[str, Any]], bool]:
    """(candidates, every state answered). Never raises."""
    try:
        data = fetch_observations()
        from app.services.geo.administrative_area_service import _cached_areas

        areas = list(_cached_areas())
    except Exception as exc:  # noqa: BLE001
        logger.warning("JPS watch failed: %s", exc)
        return [], False
    out: list[dict[str, Any]] = []
    all_ok = True
    for st in data["states"]:
        if st["levels"] is None or st["rain"] is None:
            all_ok = False
        out.extend(evaluate_state(st["code"], st["levels"], st["rain"], areas, data["fetched_at"]))
    return out, all_ok


__all__ = ["compute_observed_candidates", "evaluate_state", "fetch_observations", "format_notes", "parse_rainfall",
           "parse_water_levels", "indicator", "clear_cache", "FormatChanged", "MODEL"]
