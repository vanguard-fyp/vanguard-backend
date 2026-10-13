"""Sync the administrative_areas reference table from official open sources.

Populates / refreshes one row per Malaysian administrative district by joining:

  - DOSM population_district (district population)
      https://storage.dosm.gov.my/population/population_district.csv
      columns: state, district, date, sex, age, ethnicity, population('000)
      we keep sex=both, age=overall, ethnicity=overall, latest date.

  - PLANMalaysia "Sempadan Daerah" FeatureServer (centroid, polygon, codes)
      .../Data_Sempadan_Daerah/FeatureServer/0/query
      fields: negeri, daerah, kod_negeri, kod_daerah (+ geometry, centroid)
      returned in WGS84 (outSR=4326).

The join key is case-insensitive (state, district): DOSM uses Title Case
("Kota Bharu"), PLANMalaysia uses UPPER CASE ("KOTA BHARU").

This is reference data (population changes yearly, boundaries rarely), so it is
pulled ONCE into Supabase and read from the DB at runtime — never called in the
prediction hot path. Re-run manually or on an annual schedule.

Usage:
    uv run python supabase/sync_administrative_areas.py            # full sync
    uv run python supabase/sync_administrative_areas.py --dry-run  # no DB write
    uv run python supabase/sync_administrative_areas.py --no-geometry  # skip polygons

Requires SUPABASE_URL + a service-role/anon key in the environment (same as the
app). Uses only httpx + stdlib — no pandas/pyarrow dependency.
"""

from __future__ import annotations

import argparse
import csv
import io
import os
import sys
from typing import Any

from supabase import create_client

import httpx

# --- Source endpoints --------------------------------------------------------

DOSM_CSV_URL = "https://storage.dosm.gov.my/population/population_district.csv"

PLANMALAYSIA_QUERY_URL = (
    "https://gisdev.planmalaysia.gov.my/server/rest/services/Hosted/"
    "Data_Sempadan_Daerah/FeatureServer/0/query"
)

# DOSM population is in thousands of people.
_POPULATION_SCALE = 1000

_HTTP_TIMEOUT = 60.0


def _norm(value: str) -> str:
    """Case/space-insensitive key fragment for a state or district name."""
    return " ".join((value or "").strip().upper().split())


# Known PLANMalaysia -> DOSM spelling differences, keyed on normalised
# (state, district). Maps the PLANMalaysia name to the DOSM (state, district)
# join key so population matches. Lifts the match rate past raw string equality.
_DISTRICT_ALIAS: dict[tuple[str, str], tuple[str, str]] = {
    ("SELANGOR", "HULU LANGAT"): ("SELANGOR", "ULU LANGAT"),
    ("SELANGOR", "HULU SELANGOR"): ("SELANGOR", "ULU SELANGOR"),
    ("PERAK", "LARUT & MATANG"): ("PERAK", "LARUT DAN MATANG"),
    ("KELANTAN", "LOJING"): ("KELANTAN", "KECIL LOJING"),
    ("PULAU PINANG", "TIMOR LAUT"): ("PULAU PINANG", "TIMUR LAUT"),
    ("SABAH", "PENSIANGAN"): ("SABAH", "NABAWAN"),
    ("PERLIS", "KANGAR"): ("PERLIS", "PERLIS"),
    ("W.P. PUTRAJAYA", "PUTRAJAYA"): ("W.P. PUTRAJAYA", "W.P. PUTRAJAYA"),
    ("W.P. KUALA LUMPUR", "KUALA LUMPUR"): ("W.P. KUALA LUMPUR", "W.P. KUALA LUMPUR"),
    ("W.P. LABUAN", "W.P.LABUAN"): ("W.P. LABUAN", "W.P. LABUAN"),
}


def _join_key(state: str, district: str) -> tuple[str, str]:
    """Normalised (state, district) join key, applying known DOSM aliases."""
    key = (_norm(state), _norm(district))
    return _DISTRICT_ALIAS.get(key, key)


# --- DOSM population ---------------------------------------------------------

def fetch_dosm_population() -> dict[tuple[str, str], tuple[int, int]]:
    """Return {(norm_state, norm_district): (population_persons, year)}.

    Keeps only the totals row (sex=both, age=overall, ethnicity=overall) and,
    per district, the latest available year.
    """
    resp = httpx.get(DOSM_CSV_URL, timeout=_HTTP_TIMEOUT, follow_redirects=True)
    resp.raise_for_status()

    reader = csv.DictReader(io.StringIO(resp.text))
    latest: dict[tuple[str, str], tuple[int, int]] = {}

    for row in reader:
        if (
            row.get("sex") != "both"
            or row.get("age") != "overall"
            or row.get("ethnicity") != "overall"
        ):
            continue

        key = (_norm(row["state"]), _norm(row["district"]))
        date = row.get("date") or ""
        year = int(date[:4]) if date[:4].isdigit() else 0

        try:
            pop = int(round(float(row["population"]) * _POPULATION_SCALE))
        except (TypeError, ValueError):
            continue

        existing = latest.get(key)
        if existing is None or year > existing[1]:
            latest[key] = (pop, year)

    return latest


# --- PLANMalaysia boundaries -------------------------------------------------

def _rings_to_geojson(rings: list[list[list[float]]]) -> dict[str, Any]:
    """Convert an Esri polygon's rings into a GeoJSON Polygon geometry."""
    return {"type": "Polygon", "coordinates": rings}


def _bbox_of_rings(rings: list[list[list[float]]]) -> list[float] | None:
    """Return [min_lng, min_lat, max_lng, max_lat] for the polygon rings."""
    xs: list[float] = []
    ys: list[float] = []
    for ring in rings:
        for pt in ring:
            if len(pt) >= 2:
                xs.append(float(pt[0]))
                ys.append(float(pt[1]))
    if not xs or not ys:
        return None
    return [min(xs), min(ys), max(xs), max(ys)]


def fetch_planmalaysia_districts(with_geometry: bool = True) -> list[dict[str, Any]]:
    """Return one dict per district with codes, centroid and (optional) geometry.

    Pages through the FeatureServer (maxRecordCount ~2000, but one query returns
    all ~160 districts). Geometry is converted from Esri rings to GeoJSON.
    """
    params = {
        "where": "1=1",
        "outFields": "negeri,daerah,kod_negeri,kod_daerah",
        "returnCentroid": "true",
        "returnGeometry": "true" if with_geometry else "false",
        "outSR": "4326",
        "f": "json",
    }
    resp = httpx.get(PLANMALAYSIA_QUERY_URL, params=params, timeout=_HTTP_TIMEOUT)
    resp.raise_for_status()
    data = resp.json()

    features = data.get("features") or []
    out: list[dict[str, Any]] = []

    for feat in features:
        attrs = feat.get("attributes") or {}
        centroid = feat.get("centroid") or {}
        state = (attrs.get("negeri") or "").strip()
        district = (attrs.get("daerah") or "").strip()
        if not state or not district:
            continue

        record: dict[str, Any] = {
            "state": district_titlecase(state),
            "district": district_titlecase(district),
            "state_code": attrs.get("kod_negeri"),
            "district_code": attrs.get("kod_daerah"),
            "centroid_lat": _num(centroid.get("y")),
            "centroid_lng": _num(centroid.get("x")),
            "_norm_key": _join_key(state, district),
            "geometry": None,
            "bbox": None,
        }

        if with_geometry:
            geom = feat.get("geometry") or {}
            rings = geom.get("rings")
            if isinstance(rings, list) and rings:
                record["geometry"] = _rings_to_geojson(rings)
                record["bbox"] = _bbox_of_rings(rings)

        out.append(record)

    return out


def district_titlecase(name: str) -> str:
    """Convert an UPPER CASE PLANMalaysia name to Title Case for storage."""
    return " ".join(w.capitalize() for w in (name or "").split())


def _num(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


# --- Merge + upsert ----------------------------------------------------------

def build_rows(with_geometry: bool = True) -> list[dict[str, Any]]:
    """Join PLANMalaysia districts with DOSM population into upsert rows."""
    population = fetch_dosm_population()
    districts = fetch_planmalaysia_districts(with_geometry=with_geometry)

    rows: list[dict[str, Any]] = []
    matched = 0
    for d in districts:
        key = d.pop("_norm_key")
        pop_entry = population.get(key)
        if pop_entry is not None:
            d["population"], d["population_year"] = pop_entry
            matched += 1
        else:
            d["population"], d["population_year"] = None, None
        d["source"] = "DOSM population_district + PLANMalaysia Sempadan Daerah"
        rows.append(d)

    print(
        f"PLANMalaysia districts: {len(districts)} | "
        f"DOSM population rows: {len(population)} | matched: {matched}"
    )
    return rows

def get_supabase_client() -> Optional[Client]:
    url = os.getenv("SUPABASE_URL") 
    key = os.getenv("SUPABASE_SERVICE_ROLE_KEY") 
    if not url: 
        raise RuntimeError( "SUPABASE_URL environment variable is missing." ) 
    
    if not key: 
        raise RuntimeError( "SUPABASE_KEY environment variable is missing." ) 
    
    return create_client(url, key)

def upsert_rows(
    rows: list[dict[str, Any]],
    batch_size: int = 10,
) -> None:
    """Upsert administrative areas in small batches."""
    client = get_supabase_client()

    if client is None:
        print("ERROR: Supabase client not configured.")
        sys.exit(1)

    total = len(rows)
    written = 0

    for start in range(0, total, batch_size):
        batch = rows[start : start + batch_size]
        batch_number = start // batch_size + 1
        total_batches = (total + batch_size - 1) // batch_size

        try:
            result = (
                client.table("administrative_areas")
                .upsert(batch, on_conflict="state,district")
                .execute()
            )

            count = len(result.data or [])
            written += count

            print(
                f"Batch {batch_number}/{total_batches}: "
                f"{count} rows processed."
            )

        except Exception as exc:
            print(
                f"ERROR: Batch {batch_number}/{total_batches} failed. "
                f"Rows {start + 1}-{start + len(batch)}."
            )
            print(f"Details: {exc}")
            raise

    print(f"Sync complete. Upserted {written} rows.")


def main() -> None:
    parser = argparse.ArgumentParser(description="Sync administrative_areas reference table.")
    parser.add_argument("--dry-run", action="store_true", help="Fetch + join, print counts, no DB write.")
    parser.add_argument("--no-geometry", action="store_true", help="Skip boundary polygons (centroid only).")
    args = parser.parse_args()

    rows = build_rows(with_geometry=not args.no_geometry)

    with_pop = sum(1 for r in rows if r.get("population") is not None)
    print(f"Rows ready: {len(rows)} (with population: {with_pop})")

    if args.dry_run:
        sample = rows[0] if rows else {}
        preview = {k: v for k, v in sample.items() if k != "geometry"}
        preview["geometry"] = "<Polygon>" if sample.get("geometry") else None
        print("Sample row:", preview)
        print("Dry run — no database write.")
        return

    upsert_rows(rows)


if __name__ == "__main__":
    main()
