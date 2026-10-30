"""Evacuation routes and affected-area synthesis for mobile map endpoints."""

import time
from typing import Any, Dict, List, Optional

from fastapi import HTTPException

from app.services.base import require_supabase
from app.core.logger import logger


def _normalise_points(raw: Any) -> List[Dict[str, float]]:
    """Coerce a stored `points` value (JSONB list or JSON string) into a list
    of {lat,lng} dicts the response model can validate."""
    import json

    value = raw
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except Exception:
            return []
    points: List[Dict[str, float]] = []
    if isinstance(value, list):
        for p in value:
            if isinstance(p, dict) and p.get("lat") is not None and p.get("lng") is not None:
                try:
                    points.append({"lat": float(p["lat"]), "lng": float(p["lng"])})
                except (TypeError, ValueError):
                    continue
    return points


def list_evacuation_routes(
    lat: Optional[float] = None,
    lng: Optional[float] = None,
) -> List[Dict[str, Any]]:
    """Return active AI-recommended evacuation routes.

    When an origin (`lat`/`lng`) is supplied the routes are ordered by proximity
    of their first vertex to that origin so the nearest options surface first.
    """
    supabase = require_supabase()
    try:
        res = (
            supabase.table("evacuation_routes")
            .select("*")
            .eq("is_active", True)
            .order("generated_at", desc=True)
            .execute()
        )
    except Exception as e:
        logger.error(f"Supabase evacuation route list error: {e}")
        raise HTTPException(status_code=500, detail=str(e))

    routes: List[Dict[str, Any]] = []
    for row in (res.data or []):
        if not isinstance(row, dict):
            continue
        item = dict(row)
        item["points"] = _normalise_points(row.get("points"))
        routes.append(item)

    if lat is not None and lng is not None:
        def _origin_distance(route: Dict[str, Any]) -> float:
            pts = route.get("points") or []
            if not pts:
                return float("inf")
            first = pts[0]
            return (float(first["lat"]) - lat) ** 2 + (float(first["lng"]) - lng) ** 2

        routes.sort(key=_origin_distance)

    return routes


def list_affected_areas(strict: bool = False) -> List[Dict[str, Any]]:
    """Return active disaster impact perimeters and evacuation hazard zones.

    With ``strict=True`` a read failure is raised instead of returning ``[]``,
    so safety checks can tell "no hazard zones" from "zones unknown".
    """
    supabase = require_supabase()
    try:
        def _query() -> Any:
            return (
                supabase.table("incidents")
                .select("*")
                .not_.is_("lat", "null")
                .not_.is_("lng", "null")
                .execute()
            )

        try:
            inc_res = _query()
        except Exception as first:  # noqa: BLE001
            # Transient gateway errors (e.g. PGRST303 "JWT issued at future"
            # from Supabase's key-to-JWT exchange) usually clear on retry.
            logger.warning(f"list_affected_areas: retrying after {first}")
            time.sleep(0.5)
            inc_res = _query()
        areas: List[Dict[str, Any]] = []
        for inc in (inc_res.data or []):
            status = (inc.get("status") or "").lower().strip()
            if status in ("resolved", "archived", "rejected", "closed"):
                continue
            lat = inc.get("lat")
            lng = inc.get("lng")
            if lat is None or lng is None:
                continue
            sev = (inc.get("severity") or "Medium").capitalize()
            radius = 2000.0 if sev == "Critical" else (1200.0 if sev == "High" else (800.0 if sev == "Medium" else 500.0))
            areas.append({
                "id": f"area-{inc.get('id')}",
                "name": f"{inc.get('title', 'Disaster Zone')} Impact Zone",
                "disaster_type": inc.get("type", "Disaster"),
                "severity": sev,
                "center_lat": float(lat),
                "center_lng": float(lng),
                "radius_meters": radius,
                "description": inc.get("description") or "Active incident area with response activity.",
                "affected_population": (None if (inc.get("field_verification") or {}).get("affected_population") == "unknown" else inc.get("affected_population")),
                "field_verification": inc.get("field_verification") or {},
            })
        return areas
    except Exception as e:
        logger.warning(f"list_affected_areas synthesis error: {e}")
        if strict:
            raise
        return []
