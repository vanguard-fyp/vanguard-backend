"""PlanMalaysia ArcGIS REST layers, proxied through the backend.

Why a backend proxy: the browser cannot rely on CORS from gisdev.planmalaysia,
responses need validation (geometry inside Malaysia, attribute allow-list), and
a short cache protects a development server we do not control.

Layer facts below were verified against each layer's REST metadata on
2026-10-10 (see doc/vanguard_ai_integration_audit.md). The PlanMalaysia CCTV
layer is deliberately not proxied: it holds static camera positions only (no
image or video URL field), so it gave officers nothing actionable.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import httpx

from app.core.logger import logger

_BASE = "https://gisdev.planmalaysia.gov.my/server/rest/services"
_TIMEOUT = 15.0
_CACHE_TTL = 10 * 60.0
_MY_BBOX = (0.8, 99.6, 7.5, 119.3)


@dataclass(frozen=True)
class LayerDef:
    key: str
    label: str
    service_path: str
    category: str
    name_field: str
    attributes: dict[str, str]  # source field -> output key
    coverage: str
    notes: str
    max_records: int = 2000


LAYERS: dict[str, LayerDef] = {
    "fire_stations": LayerDef(
        key="fire_stations",
        label="Fire & rescue stations (JBPM)",
        service_path="Hosted/JUM_BALAI_BOMBA2025/FeatureServer/0",
        category="Fire Station",
        name_field="nama_balai_bomba_dan_penyelamat",
        attributes={
            "nama_balai_bomba_dan_penyelamat": "name", "negeri": "state", "alamat": "address",
            "kategori_b": "category", "jumlah_keanggotaan": "personnel_total",
        },
        coverage="National (2025 dataset)",
        notes="Station locations and published personnel totals; not live availability.",
        max_records=1000,
    ),
    "relief_centres_trg": LayerDef(
        key="relief_centres_trg",
        label="Relief centres (PPS) — Terengganu",
        service_path="Hosted/PPS_NEGERI_TRG/FeatureServer/0",
        category="Shelter",
        name_field="nama_pps",
        attributes={
            "nama_pps": "name", "negeri": "state", "daerah": "district", "kapasiti": "capacity",
            "jenis": "type", "kategori": "category",
        },
        coverage="Terengganu only",
        notes="Designated capacity, not current occupancy.",
    ),
    "flood_hotspots": LayerDef(
        key="flood_hotspots",
        label="Flood hotspots (historical)",
        service_path="Hosted/HotspotBanjir/FeatureServer/0",
        category="Flood Hotspot",
        name_field="kawasan_ba",
        attributes={
            "negeri": "state", "daerah": "district", "kawasan_ba": "area", "lembangan_": "basin",
            "jenis_banj": "flood_type", "postcode": "postcode",
        },
        coverage="Partial national coverage",
        notes="Historical hotspot locations; not a live flood extent.",
    ),
}

_cache: dict[str, tuple[float, dict[str, Any]]] = {}
_lock = threading.Lock()


def list_layers() -> list[dict[str, Any]]:
    return [
        {
            "key": d.key, "label": d.label, "category": d.category, "coverage": d.coverage,
            "notes": d.notes, "source_url": f"{_BASE}/{d.service_path}",
        }
        for d in LAYERS.values()
    ]


def _in_malaysia(lat: float, lng: float) -> bool:
    a, b, c, d = _MY_BBOX
    return a <= lat <= c and b <= lng <= d


def normalise_features(defn: LayerDef, payload: dict[str, Any]) -> tuple[list[dict[str, Any]], int]:
    """Validate ArcGIS JSON features → [{id, name, lat, lng, attributes}], invalid count."""
    out: list[dict[str, Any]] = []
    invalid = 0
    for feat in payload.get("features") or []:
        attrs = feat.get("attributes") or {}
        geom = feat.get("geometry") or {}
        try:
            lng = float(geom["x"])
            lat = float(geom["y"])
        except (KeyError, TypeError, ValueError):
            invalid += 1
            continue
        if not _in_malaysia(lat, lng):
            invalid += 1
            continue
        oid = attrs.get("objectid", attrs.get("fid", attrs.get("OBJECTID")))
        clean = {}
        for src, dst in defn.attributes.items():
            v = attrs.get(src)
            if isinstance(v, str):
                v = v.strip() or None
            clean[dst] = v
        name = attrs.get(defn.name_field)
        out.append(
            {
                "id": f"{defn.key}-{oid}",
                "name": (str(name).strip() if name else None) or f"{defn.label} #{oid}",
                "lat": round(lat, 6),
                "lng": round(lng, 6),
                "category": defn.category,
                "attributes": clean,
            }
        )
    return out, invalid


def get_layer(key: str) -> dict[str, Any]:
    """Fetch (cached) features. Never raises; failures return status='unavailable'."""
    defn = LAYERS.get(key)
    if defn is None:
        return {"layer": key, "status": "unknown_layer", "features": [], "feature_count": 0}
    now = time.time()
    with _lock:
        hit = _cache.get(key)
    if hit and now - hit[0] < _CACHE_TTL:
        return hit[1]
    url = f"{_BASE}/{defn.service_path}/query"
    params = {
        "where": "1=1",
        "outFields": ",".join(sorted({*defn.attributes.keys(), defn.name_field, "objectid", "fid"} - {""})),
        "returnGeometry": "true",
        "outSR": "4326",
        "f": "json",
        "resultRecordCount": defn.max_records,
    }
    try:
        r = httpx.get(url, params=params, timeout=_TIMEOUT)
        r.raise_for_status()
        payload = r.json()
        if "error" in payload:
            # ArcGIS reports bad outFields this way; retry with all fields.
            params["outFields"] = "*"
            r = httpx.get(url, params=params, timeout=_TIMEOUT)
            r.raise_for_status()
            payload = r.json()
            if "error" in payload:
                raise ValueError(str(payload["error"])[:200])
    except Exception as exc:  # noqa: BLE001
        logger.warning("PlanMalaysia layer %s unavailable: %s", key, exc)
        stale = hit[1] if hit else None
        if stale:
            return {**stale, "status": "degraded", "message": "Source unreachable; showing last cached copy."}
        return {
            "layer": key, "label": defn.label, "status": "unavailable", "features": [], "feature_count": 0,
            "source_url": f"{_BASE}/{defn.service_path}", "coverage": defn.coverage, "notes": defn.notes,
            "fetched_at": None, "message": "PlanMalaysia GIS service is unreachable.",
        }
    features, invalid = normalise_features(defn, payload)
    result = {
        "layer": key,
        "label": defn.label,
        "status": "ok" if not invalid else "degraded",
        "features": features,
        "feature_count": len(features),
        "invalid_features": invalid,
        "truncated": bool(payload.get("exceededTransferLimit")),
        "source_url": f"{_BASE}/{defn.service_path}",
        "coverage": defn.coverage,
        "notes": defn.notes,
        "fetched_at": datetime.now(UTC).isoformat(),
        "message": f"{invalid} feature(s) dropped for invalid geometry." if invalid else None,
    }
    with _lock:
        _cache[key] = (now, result)
    return result


__all__ = ["LAYERS", "list_layers", "get_layer", "normalise_features"]
