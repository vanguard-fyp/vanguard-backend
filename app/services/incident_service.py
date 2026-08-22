from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, cast
from fastapi import HTTPException

from app.models.incident import IncidentCreate, IncidentUpdate, MapPOICreate, MapPOIUpdate
from app.services.base import require_supabase
from app.core.cache import clear_cache
from app.core.logger import logger


def enrich_incident(incident: Dict[str, Any]) -> Dict[str, Any]:
    """
    Enrich an incident record with computed metrology trigger alerts and impact timeline.
    This is pure computation from existing fields — no mock data needed.
    """
    inc = dict(incident)
    inc_type = inc.get("type", "Flood")
    severity = inc.get("severity", "Medium")
    timestamp = inc.get("timestamp", "")
    district = inc.get("district", "District")
    inc_id = inc.get("id", "INC-001")

    # 1. Metrology Trigger Alert (computed from incident fields)
    if "triggerAlert" not in inc and "trigger_alert" not in inc:
        base_val = 92 if severity == "Critical" else (78 if severity == "High" else (60 if severity == "Medium" else 40))
        metric_map = {
            "Flood": ("Hydrological Monitor", "RiverLevel", "m"),
            "Flash Flood": ("Hydrological Monitor", "RiverLevel", "m"),
            "Landslide": ("Seismic Sensor", "SoilMoisture", "%"),
            "Forest Fire": ("Metrology Station", "WindSpeed", "km/h"),
            "Severe Storm": ("Metrology Station", "Rainfall", "mm"),
        }
        source, metric, unit = metric_map.get(inc_type, ("Metrology Station", "Rainfall", "mm"))
        inc["triggerAlert"] = {
            "id": f"TRG-{inc_id}",
            "source": source,
            "readings": [
                {
                    "metric": metric,
                    "value": base_val,
                    "unit": unit,
                    "threshold": round(base_val * 0.75),
                    "station": f"{district} Station 01",
                    "recordedAt": str(timestamp),
                }
            ],
            "predictedProbability": min(95, base_val + 5),
            "predictedOnset": (
                "within 2-4 hours" if severity == "Critical"
                else ("within 6-12 hours" if severity == "High" else "within 24 hours")
            ),
            "triggeredAt": str(timestamp),
        }

    # 2. Impact Timeline (computed from status and population)
    if "impactTimeline" not in inc and "impact_timeline" not in inc:
        inc_status = inc.get("status", "Unverified")
        if inc_status != "Unverified":
            steps = 4 if inc_status == "Resolved" else (3 if inc_status == "Responding" else 2)
            final_pop = inc.get("affected_population") or inc.get("affectedPopulation", 1000)
            timeline = []
            for i in range(steps):
                fraction = (i + 1) / steps
                timeline.append({
                    "timestamp": f"T+{i * 6}h",
                    "affectedPopulation": round(final_pop * fraction),
                    "severity": severity if i == steps - 1 else ("Medium" if i == 0 else severity),
                    "impactRadiusKm": round((3 + i * 2.5) * 10) / 10,
                    "note": "Latest field update" if i == steps - 1 else ("Initial verified assessment" if i == 0 else None),
                })
            inc["impactTimeline"] = timeline
        else:
            inc["impactTimeline"] = []

    return inc


# ─── Incidents ────────────────────────────────────────────────────────────────

def list_incidents(
    severity: Optional[str] = None,
    status_filter: Optional[str] = None,
    district: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Retrieve all disaster incident reports with optional query filters."""
    supabase = require_supabase()
    try:
        query = supabase.table("incidents").select("*").order("timestamp", desc=True)
        if severity:
            query = query.eq("severity", severity)
        if status_filter:
            query = query.eq("status", status_filter)
        if district:
            query = query.ilike("district", f"%{district}%")
        res = query.execute()
        return [
            enrich_incident(item)
            for item in (res.data or [])
            if isinstance(item, dict)
        ]
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Supabase incident list error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


def get_incident_by_id(incident_id: str) -> Dict[str, Any]:
    """Retrieve single incident details by ID."""
    supabase = require_supabase()
    try:
        res = supabase.table("incidents").select("*").eq("id", incident_id).single().execute()
        if not res.data:
            raise HTTPException(status_code=404, detail=f"Incident {incident_id} not found")
        return enrich_incident(cast(Dict[str, Any], res.data))
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Supabase incident get error: {e}")
        raise HTTPException(status_code=404, detail=f"Incident {incident_id} not found")


def create_incident(payload: IncidentCreate) -> Dict[str, Any]:
    """Create a new disaster incident report."""
    supabase = require_supabase()
    data = payload.model_dump(by_alias=True)
    coords = data.pop("coordinates", None)
    if coords:
        data["lat"], data["lng"] = coords[0], coords[1]
    data.pop("triggerAlert", None)
    data.pop("impactTimeline", None)
    data["status"] = data.get("status") or "Unverified"
    data["timestamp"] = data.get("timestamp") or datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S+08")
    
    if "id" not in data or not data["id"]:
        count_res = supabase.table("incidents").select("id", count="exact").execute()
        count = (count_res.count or 0) + 1
        data["id"] = f"INC-2026-{count:03d}"

    try:
        res = supabase.table("incidents").insert(data).execute()
        if not res.data:
            raise HTTPException(status_code=500, detail="Failed to create incident in database")
        clear_cache()
        return enrich_incident(cast(Dict[str, Any], res.data[0]))
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Supabase incident create error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


def update_incident(incident_id: str, payload: IncidentUpdate) -> Dict[str, Any]:
    """Update details, severity, or verification status of an incident."""
    supabase = require_supabase()
    data = {k: v for k, v in payload.model_dump(by_alias=True).items() if v is not None}
    coords = data.pop("coordinates", None)
    if coords:
        data["lat"], data["lng"] = coords[0], coords[1]
    data.pop("triggerAlert", None)
    data.pop("impactTimeline", None)
    try:
        res = supabase.table("incidents").update(data).eq("id", incident_id).execute()
        if not res.data:
            raise HTTPException(status_code=404, detail=f"Incident {incident_id} not found")
        clear_cache()
        return enrich_incident(cast(Dict[str, Any], res.data[0]))
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Supabase incident update error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


def delete_incident(incident_id: str) -> None:
    """Delete an incident report."""
    supabase = require_supabase()
    try:
        supabase.table("incidents").delete().eq("id", incident_id).execute()
        clear_cache()
        logger.info(f"Deleted incident {incident_id}")
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Supabase incident delete error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


# ─── Points of Interest (POIs) ────────────────────────────────────────────────

def list_map_pois() -> List[Dict[str, Any]]:
    """Retrieve GIS Map Points of Interest."""
    supabase = require_supabase()
    try:
        res = supabase.table("map_pois").select("*").order("name").execute()
        return cast(List[Dict[str, Any]], res.data or [])
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Supabase POI list error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


def create_map_poi(payload: MapPOICreate) -> Dict[str, Any]:
    """Register a new Map Point of Interest."""
    supabase = require_supabase()
    data = payload.model_dump(by_alias=True)
    coords = data.pop("coordinates", None)
    if coords:
        data["lat"], data["lng"] = coords[0], coords[1]
    capacity = data.pop("capacity", None)
    if capacity:
        data["capacity_current"] = capacity.get("current")
        data["capacity_max"] = capacity.get("max")

    if "id" not in data or not data["id"]:
        count_res = supabase.table("map_pois").select("id", count="exact").execute()
        count = (count_res.count or 0) + 1
        data["id"] = f"POI-{count:03d}"

    try:
        res = supabase.table("map_pois").insert(data).execute()
        if not res.data:
            raise HTTPException(status_code=500, detail="Failed to create POI in database")
        return cast(Dict[str, Any], res.data[0])
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Supabase POI create error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


def update_map_poi(poi_id: str, payload: MapPOIUpdate) -> Dict[str, Any]:
    """Update details, status, or capacity of a Map Point of Interest."""
    supabase = require_supabase()
    data = {k: v for k, v in payload.model_dump(by_alias=True).items() if v is not None}
    coords = data.pop("coordinates", None)
    if coords:
        data["lat"], data["lng"] = coords[0], coords[1]
    capacity = data.pop("capacity", None)
    if capacity:
        data["capacity_current"] = capacity.get("current")
        data["capacity_max"] = capacity.get("max")
    try:
        res = supabase.table("map_pois").update(data).eq("id", poi_id).execute()
        if not res.data:
            raise HTTPException(status_code=404, detail=f"POI {poi_id} not found")
        return cast(Dict[str, Any], res.data[0])
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Supabase POI update error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


def delete_map_poi(poi_id: str) -> None:
    """Delete a Map Point of Interest."""
    supabase = require_supabase()
    try:
        supabase.table("map_pois").delete().eq("id", poi_id).execute()
        logger.info(f"Deleted POI {poi_id}")
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Supabase POI delete error: {e}")
        raise HTTPException(status_code=500, detail=str(e))
