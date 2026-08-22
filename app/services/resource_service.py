from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, cast
from fastapi import HTTPException

from app.models.resource import (
    ResourceItemCreate,
    ResourceItemUpdate,
    ResourceRequestCreate,
)
from app.services.base import require_supabase
from app.core.cache import clear_cache
from app.core.logger import logger


# ─── Inventory Catalog ────────────────────────────────────────────────────────

def list_inventory() -> List[Dict[str, Any]]:
    """Retrieve current emergency relief stock levels across central depots and warehouses."""
    supabase = require_supabase()
    try:
        res = supabase.table("resource_items").select("*").order("name").execute()
        return cast(List[Dict[str, Any]], res.data or [])
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Supabase inventory list error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


def create_inventory_item(payload: ResourceItemCreate) -> Dict[str, Any]:
    """Add a new inventory stock item into central depot."""
    supabase = require_supabase()
    data = payload.model_dump(by_alias=True)
    if "id" not in data or not data["id"]:
        count_res = supabase.table("resource_items").select("id", count="exact").execute()
        count = (count_res.count or 0) + 1
        data["id"] = f"RES-{count:03d}"
    try:
        res = supabase.table("resource_items").insert(data).execute()
        if not res.data:
            raise HTTPException(status_code=500, detail="Failed to create inventory item in database")
        clear_cache()
        return cast(Dict[str, Any], res.data[0])
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Supabase inventory create error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


def update_inventory_item(item_id: str, payload: ResourceItemUpdate) -> Dict[str, Any]:
    """Update stock levels or min threshold of an inventory item."""
    supabase = require_supabase()
    data = {k: v for k, v in payload.model_dump(by_alias=True).items() if v is not None}
    try:
        res = supabase.table("resource_items").update(data).eq("id", item_id).execute()
        if not res.data:
            raise HTTPException(status_code=404, detail=f"Inventory item {item_id} not found")
        clear_cache()
        return cast(Dict[str, Any], res.data[0])
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Supabase inventory update error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


def delete_inventory_item(item_id: str) -> None:
    """Remove an inventory item from depot tracking."""
    supabase = require_supabase()
    try:
        supabase.table("resource_items").delete().eq("id", item_id).execute()
        clear_cache()
        logger.info(f"Deleted inventory item {item_id}")
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Supabase inventory delete error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


# ─── Resource Requests ────────────────────────────────────────────────────────

def list_resource_requests() -> List[Dict[str, Any]]:
    """Retrieve all resource and aid requests submitted by districts and shelters."""
    supabase = require_supabase()
    try:
        res = supabase.table("resource_requests").select("*").order("timestamp", desc=True).execute()
        return cast(List[Dict[str, Any]], res.data or [])
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Supabase resource requests list error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


def create_resource_request(payload: ResourceRequestCreate) -> Dict[str, Any]:
    """Submit a new emergency relief resource request."""
    supabase = require_supabase()
    data = payload.model_dump(by_alias=True)
    count_res = supabase.table("resource_requests").select("id", count="exact").execute()
    count = (count_res.count or 0) + 1
    data["id"] = f"REQ-2026-{count + 900:03d}"
    data["request_id"] = f"REQ-{count + 900:03d}"
    data["status"] = "Pending Approval"
    data["timestamp"] = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S+08")
    data["approved_by"] = None
    try:
        res = supabase.table("resource_requests").insert(data).execute()
        if not res.data:
            raise HTTPException(status_code=500, detail="Failed to create resource request in database")
        clear_cache()
        return cast(Dict[str, Any], res.data[0])
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Supabase resource request create error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


def approve_resource_request(request_id: str, approver_name: Optional[str] = None) -> Dict[str, Any]:
    """Approve an emergency resource requisition."""
    supabase = require_supabase()
    approver = approver_name or "NADMA Resource Officer"
    try:
        query = supabase.table("resource_requests").update({
            "status": "Approved",
            "approved_by": approver,
        })
        if request_id.startswith("REQ-2026-"):
            res = query.eq("id", request_id).execute()
        else:
            res = query.eq("request_id", request_id).execute()

        if not res.data:
            raise HTTPException(status_code=404, detail=f"Request {request_id} not found")
        clear_cache()
        return cast(Dict[str, Any], res.data[0])
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Supabase resource request approve error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


def reject_resource_request(request_id: str, approver_name: Optional[str] = None) -> Dict[str, Any]:
    """Reject an emergency resource requisition."""
    supabase = require_supabase()
    approver = approver_name or "NADMA Resource Officer"
    try:
        query = supabase.table("resource_requests").update({
            "status": "Rejected",
            "approved_by": approver,
        })
        if request_id.startswith("REQ-2026-"):
            res = query.eq("id", request_id).execute()
        else:
            res = query.eq("request_id", request_id).execute()

        if not res.data:
            raise HTTPException(status_code=404, detail=f"Request {request_id} not found")
        clear_cache()
        return cast(Dict[str, Any], res.data[0])
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Supabase resource request reject error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


def delete_resource_request(request_id: str) -> None:
    """Delete a resource request."""
    supabase = require_supabase()
    try:
        if request_id.startswith("REQ-2026-"):
            supabase.table("resource_requests").delete().eq("id", request_id).execute()
        else:
            supabase.table("resource_requests").delete().eq("request_id", request_id).execute()
        clear_cache()
        logger.info(f"Deleted resource request {request_id}")
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Supabase resource request delete error: {e}")
        raise HTTPException(status_code=500, detail=str(e))
