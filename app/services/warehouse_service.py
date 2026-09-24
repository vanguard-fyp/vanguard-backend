import logging
from typing import Any, Dict, List, Optional, cast

from fastapi import HTTPException

from app.core.cache import clear_cache
from app.models.warehouse import WarehouseCreate, WarehouseUpdate
from app.services.base import prepare_for_insert, prepare_for_update, require_supabase

logger = logging.getLogger(__name__)


def list_warehouses() -> List[Dict[str, Any]]:
    """Retrieve all strategic emergency warehouses and depots."""
    supabase = require_supabase()
    try:
        res = supabase.table("warehouses").select("*").order("name").execute()
        return cast(List[Dict[str, Any]], res.data or [])
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Supabase warehouses list error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


def get_warehouse(warehouse_id: str) -> Dict[str, Any]:
    """Fetch single warehouse record."""
    supabase = require_supabase()
    try:
        res = supabase.table("warehouses").select("*").eq("id", warehouse_id).execute()
        if not res.data:
            raise HTTPException(status_code=404, detail=f"Warehouse {warehouse_id} not found")
        return cast(Dict[str, Any], res.data[0])
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Supabase warehouse get error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


def create_warehouse(payload: WarehouseCreate) -> Dict[str, Any]:
    """Register a new disaster relief warehouse."""
    supabase = require_supabase()
    data = prepare_for_insert(payload.model_dump())
    try:
        res = supabase.table("warehouses").insert(data).execute()
        if not res.data:
            raise HTTPException(status_code=500, detail="Failed to create warehouse in database")
        clear_cache()
        return cast(Dict[str, Any], res.data[0])
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Supabase warehouse create error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


def update_warehouse(warehouse_id: str, payload: WarehouseUpdate) -> Dict[str, Any]:
    """Update warehouse details or capacity status."""
    supabase = require_supabase()
    data = prepare_for_update(payload.model_dump())
    try:
        res = supabase.table("warehouses").update(data).eq("id", warehouse_id).execute()
        if not res.data:
            raise HTTPException(status_code=404, detail=f"Warehouse {warehouse_id} not found")
        clear_cache()
        return cast(Dict[str, Any], res.data[0])
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Supabase warehouse update error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


def delete_warehouse(warehouse_id: str) -> None:
    """Delete a warehouse depot."""
    supabase = require_supabase()
    try:
        supabase.table("warehouses").delete().eq("id", warehouse_id).execute()
        clear_cache()
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Supabase warehouse delete error: {e}")
        raise HTTPException(status_code=500, detail=str(e))
