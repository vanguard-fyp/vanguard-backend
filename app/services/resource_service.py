from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, cast
from uuid import uuid4
from fastapi import HTTPException

from app.models.resource import (
    ResourceItemCreate,
    ResourceItemUpdate,
    ResourceRequestCreate,
)
from app.services.base import require_supabase, to_snake_case_dict, prepare_for_insert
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
    data = prepare_for_insert(payload.model_dump())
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


def _find_item_row(supabase: Any, item_id: str) -> Optional[Dict[str, Any]]:
    """Helper to locate an inventory row by UUID, display_id (RES-001), or prefix match."""
    # 1. Exact ID
    res = supabase.table("resource_items").select("*").eq("id", item_id).execute()
    if res.data:
        return res.data[0]
    # 2. Exact display_id
    res = supabase.table("resource_items").select("*").eq("display_id", item_id).execute()
    if res.data:
        return res.data[0]
    # 3. Uppercase match
    res = supabase.table("resource_items").select("*").eq("display_id", item_id.upper()).execute()
    if res.data:
        return res.data[0]
    return None


def _find_request_row(supabase: Any, request_id: str) -> Optional[Dict[str, Any]]:
    """Helper to locate a resource request row by UUID or request_id (REQ-2026-001)."""
    # 1. Exact ID
    res = supabase.table("resource_requests").select("*").eq("id", request_id).execute()
    if res.data:
        return res.data[0]
    # 2. Match request_id
    res = supabase.table("resource_requests").select("*").eq("request_id", request_id).execute()
    if res.data:
        return res.data[0]
    # 3. Uppercase match
    res = supabase.table("resource_requests").select("*").eq("request_id", request_id.upper()).execute()
    if res.data:
        return res.data[0]
    return None


def update_inventory_item(item_id: str, payload: ResourceItemUpdate) -> Dict[str, Any]:
    """Update stock levels or min threshold of an inventory item."""
    supabase = require_supabase()
    existing = _find_item_row(supabase, item_id)
    if not existing:
        raise HTTPException(status_code=404, detail=f"Inventory item {item_id} not found")
    real_id = existing["id"]

    data = to_snake_case_dict({k: v for k, v in payload.model_dump().items() if v is not None})
    try:
        res = supabase.table("resource_items").update(data).eq("id", real_id).execute()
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
    existing = _find_item_row(supabase, item_id)
    if not existing:
        raise HTTPException(status_code=404, detail=f"Inventory item {item_id} not found")
    real_id = existing["id"]

    try:
        supabase.table("resource_items").delete().eq("id", real_id).execute()
        clear_cache()
        logger.info(f"Deleted inventory item {item_id} ({real_id})")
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
    data = prepare_for_insert(payload.model_dump())
    token = uuid4().hex[:12].upper()
    data["request_id"] = f"RQ-{token}"
    data["status"] = "Pending Approval"
    data["timestamp"] = datetime.now(timezone.utc).isoformat()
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
    existing = _find_request_row(supabase, request_id)
    if not existing:
        raise HTTPException(status_code=404, detail=f"Request {request_id} not found")
    real_id = existing["id"]

    try:
        res = supabase.table("resource_requests").update({
            "status": "Approved",
            "approved_by": approver,
        }).eq("id", real_id).execute()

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
    existing = _find_request_row(supabase, request_id)
    if not existing:
        raise HTTPException(status_code=404, detail=f"Request {request_id} not found")
    real_id = existing["id"]

    try:
        res = supabase.table("resource_requests").update({
            "status": "Rejected",
            "approved_by": approver,
        }).eq("id", real_id).execute()

        if not res.data:
            raise HTTPException(status_code=404, detail=f"Request {request_id} not found")
        clear_cache()
        return cast(Dict[str, Any], res.data[0])
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Supabase resource request reject error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


def update_resource_request_status(request_id: str, new_status: str) -> Dict[str, Any]:
    """Update status of a resource request (e.g. Dispatched, Delivered)."""
    supabase = require_supabase()
    existing = _find_request_row(supabase, request_id)
    if not existing:
        raise HTTPException(status_code=404, detail=f"Request {request_id} not found")
    real_id = existing["id"]

    try:
        res = supabase.table("resource_requests").update({"status": new_status}).eq("id", real_id).execute()
        if not res.data:
            raise HTTPException(status_code=404, detail=f"Request {request_id} not found")
        clear_cache()
        return cast(Dict[str, Any], res.data[0])
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Supabase resource request status update error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


def delete_resource_request(request_id: str) -> None:
    """Delete a resource request."""
    supabase = require_supabase()
    existing = _find_request_row(supabase, request_id)
    if not existing:
        raise HTTPException(status_code=404, detail=f"Request {request_id} not found")
    real_id = existing["id"]

    try:
        supabase.table("resource_requests").delete().eq("id", real_id).execute()
        clear_cache()
        logger.info(f"Deleted resource request {request_id} ({real_id})")
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Supabase resource request delete error: {e}")
        raise HTTPException(status_code=500, detail=str(e))
