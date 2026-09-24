from typing import Any, Dict, List, Optional, cast
from uuid import uuid4
from fastapi import HTTPException

from app.models.resource import (
    ResourceItemCreate,
    ResourceItemUpdate,
    ResourceRequestCreate,
)
from app.services.base import (
    require_supabase,
    to_snake_case_dict,
    prepare_for_insert,
    prepare_for_update,
    get_myr_now,
    get_myr_now_iso,
)
from app.core.cache import clear_cache
from app.core.logger import logger


# ─── Inventory Catalog ────────────────────────────────────────────────────────

def list_inventory() -> List[Dict[str, Any]]:
    """Retrieve current emergency relief stock levels across central depots and warehouses."""
    supabase = require_supabase()
    try:
        res = supabase.table("resource_items").select("*").order("name").execute()
        rows: List[Dict[str, Any]] = res.data or []
        warehouse_ids = {r["warehouse_id"] for r in rows if r.get("warehouse_id")}
        wh_map: Dict[str, str] = {}
        if warehouse_ids:
            try:
                wh_res = supabase.table("warehouses").select("id, name, state, district").in_("id", list(warehouse_ids)).execute()
                for wh in wh_res.data or []:
                    wh_map[wh["id"]] = f"{wh['name']} ({wh.get('district', '')}, {wh.get('state', '')})"
            except Exception as whe:
                logger.warning(f"Could not load warehouses for inventory: {whe}")
        for r in rows:
            wid = r.get("warehouse_id")
            if wid and wid in wh_map:
                r["warehouse_location"] = wh_map[wid]
            elif not r.get("warehouse_location"):
                r["warehouse_location"] = "Central Logistics Depot"
        return rows
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Supabase inventory list error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


def create_inventory_item(payload: ResourceItemCreate) -> Dict[str, Any]:
    """Add a new inventory stock item into central depot."""
    supabase = require_supabase()
    data = prepare_for_insert(payload.model_dump())
    data.pop("warehouse_location", None)
    if not data.get("display_id"):
        try:
            count_res = supabase.table("resource_items").select("id", count="exact").execute()
            count = (count_res.count or 0) + 1
        except Exception:
            count = 1
        data["display_id"] = f"RES-{count:03d}"

    try:
        res = supabase.table("resource_items").insert(data).execute()
        if not res.data:
            raise HTTPException(status_code=500, detail="Failed to create inventory item in database")
        clear_cache()
        row = cast(Dict[str, Any], res.data[0])
        # Populate warehouse_location for frontend consumption
        wid = row.get("warehouse_id")
        if wid:
            try:
                wh_res = supabase.table("warehouses").select("name, state, district").eq("id", wid).execute()
                if wh_res.data:
                    wh = wh_res.data[0]
                    row["warehouse_location"] = f"{wh['name']} ({wh.get('district', '')}, {wh.get('state', '')})"
            except Exception:
                pass
        if not row.get("warehouse_location"):
            row["warehouse_location"] = "Central Logistics Depot"
        return row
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
        return cast(Dict[str, Any], res.data[0])
    # 2. Exact display_id
    res = supabase.table("resource_items").select("*").eq("display_id", item_id).execute()
    if res.data:
        return cast(Dict[str, Any], res.data[0])
    # 3. Uppercase match
    res = supabase.table("resource_items").select("*").eq("display_id", item_id.upper()).execute()
    if res.data:
        return cast(Dict[str, Any], res.data[0])
    return None


def _find_request_row(supabase: Any, request_id: str) -> Optional[Dict[str, Any]]:
    """Helper to locate a resource request row by UUID or request_id (REQ-2026-001)."""
    # 1. Exact ID
    res = supabase.table("resource_requests").select("*").eq("id", request_id).execute()
    if res.data:
        return cast(Dict[str, Any], res.data[0])
    # 2. Match request_id
    res = supabase.table("resource_requests").select("*").eq("request_id", request_id).execute()
    if res.data:
        return cast(Dict[str, Any], res.data[0])
    # 3. Uppercase match
    res = supabase.table("resource_requests").select("*").eq("request_id", request_id.upper()).execute()
    if res.data:
        return cast(Dict[str, Any], res.data[0])
    return None


def update_inventory_item(item_id: str, payload: ResourceItemUpdate) -> Dict[str, Any]:
    """Update stock levels or min threshold of an inventory item."""
    supabase = require_supabase()
    existing = _find_item_row(supabase, item_id)
    if not existing:
        raise HTTPException(status_code=404, detail=f"Inventory item {item_id} not found")
    real_id = existing["id"]

    data = prepare_for_update(payload.model_dump())
    data.pop("warehouse_location", None)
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
        rows: List[Dict[str, Any]] = res.data or []
        
        # Collect distinct user IDs (both requestors and approvers)
        user_ids = {r["approved_by_user_id"] for r in rows if r.get("approved_by_user_id")}
        user_ids.update({r["request_user_id"] for r in rows if r.get("request_user_id")})
        
        user_map: Dict[str, str] = {}
        if user_ids:
            try:
                u_res = supabase.table("users").select("id, name, role, agency").in_("id", list(user_ids)).execute()
                for u in u_res.data or []:
                    role_agency = f" ({u.get('role', '')} - {u.get('agency', 'NADMA')})" if u.get('role') else ""
                    user_map[u["id"]] = f"{u.get('name', 'Officer')}{role_agency}"
            except Exception as ue:
                logger.warning(f"Could not load users for resource requests: {ue}")

        for row in rows:
            uid = row.get("approved_by_user_id")
            if uid and uid in user_map:
                row["approved_by"] = user_map[uid]
            else:
                row["approved_by"] = None

            ruid = row.get("request_user_id")
            if ruid and ruid in user_map:
                row["requestor_name"] = user_map[ruid]
            elif not row.get("requestor_name"):
                row["requestor_name"] = "Field Relief Officer"

        return rows
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Supabase resource requests list error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


def create_resource_request(payload: ResourceRequestCreate) -> Dict[str, Any]:
    """Submit a new emergency relief resource request."""
    supabase = require_supabase()
    data = prepare_for_insert(payload.model_dump())
    
    current_year = get_myr_now().year
    if not data.get("request_id"):
        try:
            # Look up existing requests for current year to calculate next sequence
            res_all = supabase.table("resource_requests").select("request_id").like("request_id", f"REQ-{current_year}-%").execute()
            count = len(res_all.data or []) + 1
        except Exception:
            count = 1
        data["request_id"] = f"REQ-{current_year}-{count:03d}"

    data["status"] = "Pending Approval"
    data["timestamp"] = get_myr_now_iso()
    data.pop("approved_by", None)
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


def approve_resource_request(
    request_id: str,
    approver_name: Optional[str] = None,
    approver_user_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Approve an emergency resource requisition."""
    supabase = require_supabase()
    existing = _find_request_row(supabase, request_id)
    if not existing:
        raise HTTPException(status_code=404, detail=f"Request {request_id} not found")
    real_id = existing["id"]

    update_payload: Dict[str, Any] = {
        "status": "Approved",
        "updated_at": get_myr_now_iso(),
    }
    if approver_user_id:
        update_payload["approved_by_user_id"] = approver_user_id

    try:
        res = supabase.table("resource_requests").update(update_payload).eq("id", real_id).execute()

        if not res.data:
            raise HTTPException(status_code=404, detail=f"Request {request_id} not found")
        clear_cache()
        row = cast(Dict[str, Any], res.data[0])
        row["approved_by"] = approver_name
        return row
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Supabase resource request approve error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


def reject_resource_request(
    request_id: str,
    approver_name: Optional[str] = None,
    approver_user_id: Optional[str] = None,
    rejection_reason: Optional[str] = None,
) -> Dict[str, Any]:
    """Reject an emergency resource requisition."""
    supabase = require_supabase()
    existing = _find_request_row(supabase, request_id)
    if not existing:
        raise HTTPException(status_code=404, detail=f"Request {request_id} not found")
    real_id = existing["id"]

    update_payload: Dict[str, Any] = {
        "status": "Rejected",
        "updated_at": get_myr_now_iso(),
    }
    if approver_user_id:
        update_payload["approved_by_user_id"] = approver_user_id
    if rejection_reason:
        update_payload["rejection_reason"] = rejection_reason

    try:
        res = supabase.table("resource_requests").update(update_payload).eq("id", real_id).execute()

        if not res.data:
            raise HTTPException(status_code=404, detail=f"Request {request_id} not found")
        clear_cache()
        row = cast(Dict[str, Any], res.data[0])
        row["approved_by"] = approver_name
        return row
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
        res = supabase.table("resource_requests").update({
            "status": new_status,
            "updated_at": get_myr_now_iso(),
        }).eq("id", real_id).execute()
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
