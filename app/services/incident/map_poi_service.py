from typing import Any, Dict, List, cast

from fastapi import HTTPException

from app.models.incident import MapPOICreate, MapPOIUpdate
from app.services.base import require_supabase
from app.core.logger import logger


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


def list_pois_by_category_status(
    categories: list[str],
    statuses: list[str],
) -> List[Dict[str, Any]]:
    """Return map_pois rows filtered by category and status (agent-facing read)."""
    try:
        supabase = require_supabase()
        res = (
            supabase.table("map_pois")
            .select("*")
            .in_("category", categories)
            .in_("status", statuses)
            .execute()
        )
        return list(res.data or [])
    except Exception as e:
        logger.warning(f"list_pois_by_category_status failed: {e}")
        return []
