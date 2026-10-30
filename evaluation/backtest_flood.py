"""Back-test of the forecast-watch flood rule against official NADMA flood records (Pahang).

Replays the live rule (``forecast_watch.evaluate``, unchanged) for every district and
day from 2023-01-01 to 2026-06-27, feeding it what actually happened: ERA5 daily rain
and GloFAS daily river flow at the district centre (Open-Meteo). This is a "perfect
forecast" hindcast: it measures the rule, not the weather forecast, so it is an upper
bound on live performance.

Variants (local lines are from history up to 2022 unless named "-2024"):
  fixed           national lines (60 mm / 24 h, 90 mm / 72 h, river 1.5x today), district centre
  local-2024      district lines from 1995-2024 rain / 2000-2024 river (the v2 production
                  setting; overlaps the 2023-2024 test years)
  local           the same lines from data up to 2022 only (strictly out of sample)
  T3 variants     rain at 3 or 5 points across the district (alarm if any point crosses the
                  district line), the river read at the district's main river (of 12 points
                  sampled inside the boundary, the GloFAS cell with the highest median flow
                  2000-2022), and/or no "river 1.5x today" fallback for small streams

Scoring, per district:
  detected   an alarm issued 0-3 days before the flood's start date (lead time = days)
  late       no early alarm, but one during the flood
  missed     neither
  episodes   consecutive alarm days; a false alarm is an episode that does not touch any
             recorded flood (3 days before its start to its end)

Ground truth: evaluation/nadma_pahang_disasters_2023_2026.csv, parsed from NADMA's
"Laporan Ringkas Statistik Bencana" for Pahang (floods recorded with evacuation
centres; smaller floods without one are not in it, so some "false alarms" may be real).

Run from vanguard-backend:  .venv/Scripts/python.exe evaluation/backtest_flood.py
Downloads are cached in .cache/backtest/ (about 22 Open-Meteo requests on the first run).
"""

from __future__ import annotations

import csv
import json
import sys
import time
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.services.intelligence import climatology, forecast_watch  # noqa: E402
from app.services.system import settings_service  # noqa: E402

settings_service._load_rows = lambda: {}  # code defaults (60 mm, 72 h window); no database needed

EVENTS_CSV = ROOT / "evaluation" / "nadma_pahang_disasters_2023_2026.csv"
CACHE = ROOT / ".cache" / "backtest"
REPORT = ROOT / "evaluation" / "backtest_flood_results.md"
PER_EVENT_CSV = CACHE / "events.csv"  # per-event detail, for debugging only
# The live rule (forecast_watch v3) and the figure shown on flood predictions.
LIVE_VARIANT = "local, 3 points + main river"
FIGURE_FILE = ROOT / "app" / "services" / "intelligence" / "data" / "flood_backtest.json"
BANDS = [("just over the danger line", 1.0, 1.25), ("well over the danger line", 1.25, 99.0)]

TEST_START, TEST_END = date(2023, 1, 1), date(2026, 6, 27)
FETCH_END = date(2026, 7, 31)
POINTS_START = date(2022, 12, 1)  # extra rain points: the test period only
RIVER_CANDIDATES = 12
WINDOW_H = 72
LEAD_DAYS = 3  # the rule looks 72 h ahead

# District centres (administrative_areas.centroid_*).
DISTRICTS = {
    "Bentong": (3.382577, 102.013974), "Bera": (3.171438, 102.560846),
    "Cameron Highlands": (4.472754, 101.477429), "Jerantut": (4.259306, 102.554030),
    "Kuantan": (3.859078, 103.090272), "Lipis": (4.346201, 101.915664),
    "Maran": (3.619382, 102.666577), "Pekan": (3.339282, 103.185999),
    "Raub": (3.862572, 101.832863), "Rompin": (2.871089, 103.141963),
    "Temerloh": (3.591913, 102.264604),
}


# ---------------------------------------------------------------------------
# Data
# ---------------------------------------------------------------------------
def _fetch(kind: str, name: str, lat: float, lng: float) -> dict[str, float | None]:
    """{date: value} from the cache, or Open-Meteo (once)."""
    path = CACHE / f"{kind}_{name.replace(' ', '_')}.json"
    if path.exists():
        cached: dict[str, float | None] = json.loads(path.read_text(encoding="utf-8"))
        return cached
    if kind == "rain":
        url, key = climatology.ARCHIVE_URL, "precipitation_sum"
        params = {"latitude": lat, "longitude": lng, "daily": key, "timezone": "Asia/Kuala_Lumpur",
                  "start_date": "1995-01-01", "end_date": FETCH_END.isoformat()}
    else:
        url, key = climatology.FLOOD_URL, "river_discharge"
        params = {"latitude": lat, "longitude": lng, "daily": key, "cell_selection": "nearest",
                  "start_date": "2000-01-01", "end_date": FETCH_END.isoformat()}
    for attempt in range(4):
        try:
            r = httpx.get(url, params=params, timeout=90)
            r.raise_for_status()
            daily = r.json()["daily"]
            series = dict(zip(daily["time"], daily[key], strict=False))
            CACHE.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(series), encoding="utf-8")
            time.sleep(1.0)  # be gentle with the free API
            return series
        except Exception as exc:  # noqa: BLE001
            print(f"  {kind} {name}: attempt {attempt + 1} failed: {exc}")
            time.sleep(20 * (attempt + 1))  # 429: wait out Open-Meteo's per-minute limit
    raise SystemExit(f"Could not download {kind} for {name}")


def _fetch_points(kind: str, name: str, points: list[tuple[float, float]]) -> list[dict[str, float | None]]:
    """One batched request for several points; [{date: value}] in point order."""
    path = CACHE / f"{kind}_{'pick' if kind == 'river' else 'pts'}{len(points)}_{name.replace(' ', '_')}.json"
    if path.exists():
        cached: list[dict[str, float | None]] = json.loads(path.read_text(encoding="utf-8"))
        return cached
    lats, lngs = ",".join(str(p[0]) for p in points), ",".join(str(p[1]) for p in points)
    if kind == "rain":
        url, key = climatology.ARCHIVE_URL, "precipitation_sum"
        params = {"latitude": lats, "longitude": lngs, "daily": key, "timezone": "Asia/Kuala_Lumpur",
                  "start_date": POINTS_START.isoformat(), "end_date": FETCH_END.isoformat()}
    else:
        url, key = climatology.FLOOD_URL, "river_discharge"
        # One year is enough to tell the main river from side streams; the full history is
        # then fetched for that one cell only (keeps the shared Open-Meteo quota safe).
        params = {"latitude": lats, "longitude": lngs, "daily": key, "cell_selection": "nearest",
                  "start_date": "2022-01-01", "end_date": "2022-12-31"}
    for attempt in range(4):
        try:
            r = httpx.get(url, params=params, timeout=180)
            r.raise_for_status()
            body = r.json()
            body = body if isinstance(body, list) else [body]
            series = [dict(zip(b["daily"]["time"], b["daily"][key], strict=False)) for b in body]
            CACHE.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(series), encoding="utf-8")
            time.sleep(2.0)
            return series
        except Exception as exc:  # noqa: BLE001
            print(f"  {kind} points {name}: attempt {attempt + 1} failed: {exc}")
            time.sleep(15 * (attempt + 1))
    raise SystemExit(f"Could not download {kind} points for {name}")


def load_areas() -> dict[str, dict[str, Any]]:
    """Pahang districts with boundaries (cached from administrative_areas)."""
    path = CACHE / "pahang_areas.json"
    if not path.exists():
        from app.services.geo import administrative_area_service as aas

        rows = [a for a in aas.list_administrative_areas(include_geometry=True) if str(a.get("state")).lower() == "pahang"]
        CACHE.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(rows, default=str), encoding="utf-8")
    return {a["district"]: a for a in json.loads(path.read_text(encoding="utf-8"))}


def main_river(series: list[dict[str, Any]]) -> int:
    """Index of the candidate cell with the highest median flow in 2022 (the district's main river)."""
    def med(s: dict[str, Any]) -> float:
        v = sorted(x for x in s.values() if x is not None)
        return v[len(v) // 2] if v else 0.0
    return max(range(len(series)), key=lambda i: med(series[i]))


def _summary(rain: dict[str, Any], river: dict[str, Any], last_year: int) -> dict[str, Any]:
    """Local danger lines from history up to ``last_year`` (same code as production)."""
    rt = [t for t in sorted(rain) if "1995" <= t[:4] <= str(last_year)]
    vt = [t for t in sorted(river) if "2000" <= t[:4] <= str(last_year)]
    return {"rain": climatology.summarise_rain(rt, [rain[t] for t in rt]),
            "river": climatology.summarise_river(vt, [river[t] for t in vt])}


# ---------------------------------------------------------------------------
# Replay
# ---------------------------------------------------------------------------
def _day(d: date, k: int) -> str:
    return (d + timedelta(days=k)).isoformat()


def alarm(d: date, rains: list[dict[str, Any]], river: dict[str, Any], clim: dict[str, Any] | None,
          fallback: bool = True) -> dict[str, Any] | None:
    """Run the live rule as if issued at the start of day ``d`` with a perfect 72 h forecast,
    once per rain point; the strongest hit counts. ``fallback=False`` drops the "river 1.5x
    today" check used when a district has no usable river line."""
    flows = [river.get(_day(d, k)) for k in range(-30, 7)]
    riv = SimpleNamespace(discharge_m3s=flows, today_index=30) if any(v is not None for v in flows) else None
    river_line = ((clim or {}).get("river") or {}).get("river_rp2_m3s") or 0.0
    if not fallback and river_line < forecast_watch.MIN_RIVER_M3S:
        riv = None
    best = None
    for rain in rains:
        hourly = [((rain.get(_day(d, k)) or 0.0) / 24.0) for k in range(3) for _ in range(24)]
        hit = forecast_watch.evaluate("flood", SimpleNamespace(precip_mm=hourly), riv, None, WINDOW_H, clim)
        if hit and (best is None or hit["intensity"] > best["intensity"]):
            best = hit
    return best


@dataclass
class Event:
    district: str
    start: date
    end: date
    victims: int


def load_events() -> list[Event]:
    out = []
    with EVENTS_CSV.open(encoding="utf-8") as f:
        for row in csv.DictReader(f):
            if row["hazard"] == "Flood":
                out.append(Event(row["district"], date.fromisoformat(row["start"]),
                                 date.fromisoformat(row["end"]), int(row["victims"])))
    return out


def episodes(days: list[date]) -> list[tuple[date, date]]:
    eps: list[tuple[date, date]] = []
    for d in sorted(days):
        if eps and (d - eps[-1][1]).days <= 1:
            eps[-1] = (eps[-1][0], d)
        else:
            eps.append((d, d))
    return eps


def score(variant: str, alarms: dict[str, list[date]], events: list[Event],
          strength: dict[tuple[str, date], float] | None = None) -> dict[str, Any]:
    per_event: list[dict[str, Any]] = []
    lead_times: list[int] = []
    for ev in events:
        days = alarms[ev.district]
        early = [d for d in days if ev.start - timedelta(days=LEAD_DAYS) <= d <= ev.start]
        during = [d for d in days if ev.start < d <= ev.end]
        if early:
            lead = (ev.start - min(early)).days
            lead_times.append(lead)
            outcome = "detected"
        else:
            lead, outcome = None, "late" if during else "missed"
        per_event.append({"variant": variant, "district": ev.district, "start": ev.start.isoformat(),
                          "end": ev.end.isoformat(), "victims": ev.victims, "outcome": outcome, "lead_days": lead})
    total_eps = false_eps = alarm_days = 0
    episode_log: list[dict[str, Any]] = []
    for name, days in alarms.items():
        windows = [(e.start - timedelta(days=LEAD_DAYS), e.end) for e in events if e.district == name]
        for a, b in episodes(days):
            total_eps += 1
            hit = any(a <= w_end and b >= w_start for w_start, w_end in windows)
            if not hit:
                false_eps += 1
            peak = max((strength or {}).get((name, a + timedelta(days=k)), 0.0) for k in range((b - a).days + 1))
            episode_log.append({"district": name, "start": a.isoformat(), "end": b.isoformat(),
                                "peak_intensity": peak, "flood": hit})
        alarm_days += len(days)
    n = len(events)
    det = sum(1 for e in per_event if e["outcome"] == "detected")
    late = sum(1 for e in per_event if e["outcome"] == "late")
    big = [e for e in per_event if e["victims"] >= 500]
    years = ((TEST_END - TEST_START).days + 1) / 365.25
    return {
        "variant": variant, "events": n, "detected": det, "late": late, "missed": n - det - late,
        "pod": det / n, "pod_incl_late": (det + late) / n,
        "big_events": len(big), "big_detected": sum(1 for e in big if e["outcome"] == "detected"),
        "lead_median": sorted(lead_times)[len(lead_times) // 2] if lead_times else None,
        "episodes": total_eps, "false_episodes": false_eps,
        "far": false_eps / total_eps if total_eps else 0.0,
        "false_per_district_year": false_eps / (len(alarms) * years),
        "alarm_days": alarm_days, "per_event": per_event, "episodes_log": episode_log,
    }


VARIANTS = [
    # name, rain points, river ("centre" | "main"), river fallback, climate history to
    ("fixed", 1, "centre", True, None),
    ("local-2024", 1, "centre", True, 2024),
    ("local", 1, "centre", True, 2022),
    ("local, no 1.5x fallback", 1, "centre", False, 2022),
    ("local, rain at 3 points", 3, "centre", True, 2022),
    ("local, rain at 5 points", 5, "centre", True, 2022),
    ("local, main river", 1, "main", False, 2022),
    ("local, 3 points + main river", 3, "main", False, 2022),
    ("local, 5 points + main river", 5, "main", False, 2022),
]


def main() -> None:
    from app.services.geo.administrative_area_service import sample_points

    events = load_events()
    areas = load_areas()
    print(f"{len(events)} NADMA flood records, {len(DISTRICTS)} districts")
    data: dict[str, tuple[dict[str, Any], dict[str, Any]]] = {}
    extra_rain: dict[str, list[dict[str, Any]]] = {}
    river_cells: dict[str, dict[str, Any]] = {}
    river_points: dict[str, tuple[float, float]] = {}
    for name, (lat, lng) in DISTRICTS.items():
        print(f"data: {name}")
        data[name] = (_fetch("rain", name, lat, lng), _fetch("river", name, lat, lng))
        pts = sample_points(areas[name], 5)
        extra_rain[name] = _fetch_points("rain", name, pts[1:]) if len(pts) > 1 else []
        cands = sample_points(areas[name], RIVER_CANDIDATES)
        main = cands[main_river(_fetch_points("river", name, cands))]
        river_points[name] = main
        river_cells[name] = _fetch("river", f"{name} main", *main)

    coverage = {}
    for name, (rain, river) in data.items():
        test_days = [_day(TEST_START, k) for k in range((TEST_END - TEST_START).days + 4)]
        coverage[name] = (sum(rain.get(t) is not None for t in test_days) / len(test_days),
                          sum(river.get(t) is not None for t in test_days) / len(test_days))

    results: list[dict[str, Any]] = []
    lines: dict[str, Any] = {}
    chosen: dict[str, tuple[float, float]] = {}
    for variant, n_points, river_mode, fallback, last in VARIANTS:
        alarms: dict[str, list[date]] = {n: [] for n in DISTRICTS}
        strength: dict[tuple[str, date], float] = {}
        for name in DISTRICTS:
            rain, centre_river = data[name]
            clim = _summary(rain, centre_river, last) if last else None
            river = centre_river
            if river_mode == "main" and clim is not None:
                river = river_cells[name]
                chosen[name] = river_points[name]
                vt = [t for t in sorted(river) if "2000" <= t[:4] <= str(last)]
                clim = {**clim, "river": climatology.summarise_river(vt, [river[t] for t in vt])}
            if variant == "local":
                lines[name] = clim
            if variant == "local, main river":
                lines[name + " (main river)"] = clim
            rains = [rain] + extra_rain[name][: n_points - 1]
            d = TEST_START
            while d <= TEST_END:
                hit = alarm(d, rains, river, clim, fallback)
                if hit:
                    alarms[name].append(d)
                    strength[(name, d)] = hit["intensity"]
                d += timedelta(days=1)
        results.append(score(variant, alarms, events, strength))
        print(f"{variant}: done")

    with PER_EVENT_CSV.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(results[0]["per_event"][0]))
        w.writeheader()
        for r in results:
            w.writerows(r["per_event"])
    (CACHE / "results.json").write_text(json.dumps(results, default=str), encoding="utf-8")
    write_report(results, lines, coverage, chosen)
    write_figure(next(r for r in results if r["variant"] == LIVE_VARIANT))
    for r in results:
        print(f"{r['variant']:<30} detected {r['detected']}/{r['events']} ({r['pod']:.0%}), large {r['big_detected']}/"
              f"{r['big_events']}, false {r['false_episodes']}/{r['episodes']} ({r['far']:.0%}), "
              f"{r['false_per_district_year']:.1f}/district-yr")
    print(f"report: {REPORT}")


def write_figure(result: dict[str, Any]) -> None:
    """How often an alarm of each strength touched a recorded flood (shown on live flood predictions)."""
    bands = []
    for label, lo, hi in BANDS:
        eps = [e for e in result["episodes_log"] if lo <= e["peak_intensity"] < hi]
        bands.append({"label": label, "min": lo, "max": hi, "alarms": len(eps),
                      "followed_by_flood": sum(1 for e in eps if e["flood"])})
    figure = {
        "region": "Pahang (11 districts)", "period": f"{TEST_START:%Y-%m} to {TEST_END:%Y-%m}",
        "source": "NADMA flood records (floods that opened evacuation centres)",
        "note": "Back-test with the weather that actually happened; live forecasts are less exact, and smaller "
                "floods without evacuation are not recorded. Pahang only.",
        "variant": LIVE_VARIANT, "bands": bands,
    }
    FIGURE_FILE.parent.mkdir(parents=True, exist_ok=True)
    FIGURE_FILE.write_text(json.dumps(figure, indent=1) + "\n", encoding="utf-8")


def write_report(results: list[dict[str, Any]], lines: dict[str, Any], coverage: dict[str, Any],
                 chosen: dict[str, Any]) -> None:
    out = [
        "# Flood rule back-test: Pahang, 2023 - mid 2026",
        "",
        "Generated by `evaluation/backtest_flood.py`. Ground truth: 80 NADMA flood records "
        "(`nadma_pahang_disasters_2023_2026.csv`). Weather: ERA5 daily rain and GloFAS daily river flow at each "
        "district centre (Open-Meteo), fed to the live `forecast_watch.evaluate` as a perfect 72 h forecast.",
        "",
        "| Variant | Detected 0-3 d ahead | Late (during flood) | Missed | Large floods (500+ victims) detected | "
        "Median lead | Alarm episodes | False alarms | False alarms per district-year |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for r in results:
        out.append(f"| {r['variant']} | {r['detected']}/{r['events']} ({r['pod']:.0%}) | {r['late']} | {r['missed']} | "
                   f"{r['big_detected']}/{r['big_events']} | {r['lead_median']} d | {r['episodes']} | "
                   f"{r['false_episodes']} ({r['far']:.0%}) | {r['false_per_district_year']:.1f} |")
    out += ["", "## Local danger lines (history to 2022)", "",
            "| District | Rain 1-in-2-yr day (mm) | Rain 1-in-2-yr 3 days (mm) | River 1-in-2-yr flow at centre (m3/s) | "
            "Main river cell | River 1-in-2-yr flow at main river (m3/s) | Test data coverage rain / river |",
            "|---|---|---|---|---|---|---|"]
    for name in DISTRICTS:
        centre = lines.get(name) or {}
        main = lines.get(name + " (main river)") or {}
        rain, river, mriver = centre.get("rain") or {}, centre.get("river") or {}, main.get("river") or {}
        cell = chosen.get(name)
        cov = coverage[name]
        out.append(f"| {name} | {rain.get('rain_1d_rp2', '-')} | {rain.get('rain_3d_rp2', '-')} | "
                   f"{river.get('river_rp2_m3s', '-')} | {cell[0]:.3f}, {cell[1]:.3f} | {mriver.get('river_rp2_m3s', '-')} | "
                   f"{cov[0]:.0%} / {cov[1]:.0%} |" if cell else f"| {name} | - | - | - | - | - | - |")
    out += ["", "## How to read this", "",
            "- Perfect-forecast hindcast: it uses the rain and river flow that actually happened, so real forecasts "
            "will do worse (wrong timing, wrong amounts). It tests whether the rule's danger lines separate flood "
            "days from ordinary days.",
            "- One point per district (its centre). ERA5 (~25 km) smooths out local downpours and the nearest GloFAS "
            "cell may be a minor stream, so floods caused elsewhere in the district can be missed.",
            "- NADMA records floods that opened evacuation centres. Smaller floods are not recorded, so some "
            "'false alarms' may be real floods without evacuation.",
            "- `local-2024` uses climate history to 2024, which overlaps the 2023-2024 test years; every other local "
            "variant uses history to 2022 only, so it is a fair comparison with `fixed`.",
            "- Rain at several points: the alarm fires if any point crosses the district's 1-in-2-year line (taken "
            "at the centre). More points can only add alarms, so they raise both detections and false alarms.",
            "- One empty duplicate record (Temerloh 19/12/2025, 0 victims, inside the 19-22/12/2025 flood) was "
            "dropped; the report's own total is 80 floods."]
    REPORT.write_text("\n".join(out) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
