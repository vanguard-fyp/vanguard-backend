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


# ─── Helper Functions ─────────────────────────────────────────────────────────

def _get_or_create_resource_type(
    supabase: Any,
    name: str,
    category: str = "Emergency supplies",
    unit: str = "units",
    display_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Find existing resource_type or insert a new one."""
    try:
        res = supabase.table("resource_types").select("*").ilike("name", name.strip()).execute()
        if res.data and len(res.data) > 0:
            return cast(Dict[str, Any], res.data[0])
    except Exception as e:
        logger.warning(f"Lookup resource_type failed: {e}")

    if not display_id:
        try:
            count_res = supabase.table("resource_types").select("id", count="exact").execute()
            count = (count_res.count or 0) + 1
        except Exception:
            count = 1
        display_id = f"RES-{count:03d}"

    new_type = {
        "id": str(uuid4()),
        "display_id": display_id,
        "name": name.strip(),
        "category": category,
        "unit": unit,
    }
    try:
        insert_res = supabase.table("resource_types").insert(new_type).execute()
        if insert_res.data:
            return cast(Dict[str, Any], insert_res.data[0])
    except Exception as e:
        logger.warning(f"Insert resource_type failed: {e}")
        # Retry lookup in case of race condition
        res = supabase.table("resource_types").select("*").ilike("name", name.strip()).execute()
        if res.data and len(res.data) > 0:
            return cast(Dict[str, Any], res.data[0])

    return new_type


def _get_default_warehouse_id(supabase: Any) -> str:
    """Return the ID of the first available warehouse or a fallback."""
    try:
        res = supabase.table("warehouses").select("id").limit(1).execute()
        if res.data and len(res.data) > 0:
            return str(res.data[0]["id"])
    except Exception as e:
        logger.warning(f"Could not load default warehouse: {e}")
    return "00000005-0000-4000-8000-000000000001"


# ─── Inventory Catalog ────────────────────────────────────────────────────────

def list_inventory() -> List[Dict[str, Any]]:
    """Retrieve current emergency relief stock levels across central depots and warehouses."""
    supabase = require_supabase()
    try:
        # 1. Fetch warehouse_inventory with joined resource_types and warehouses
        res = (
            supabase.table("warehouse_inventory")
            .select("*, resource_types(*), warehouses(*)")
            .order("created_at")
            .execute()
        )
        rows: List[Dict[str, Any]] = []
        for r in res.data or []:
            rt = r.get("resource_types") or {}
            wh = r.get("warehouses") or {}
            wh_loc = (
                f"{wh.get('name', 'Central Depot')} ({wh.get('district', '')}, {wh.get('state', '')})"
                if wh.get("name")
                else "Central Logistics Depot"
            )
            stock = r.get("stock_level", 0)
            min_th = r.get("min_threshold", 0)
            status = r.get("status") or ("Critical" if stock == 0 else ("Low Stock" if stock <= min_th else "Sufficient"))

            rows.append({
                "id": r.get("id"),
                "resource_type_id": r.get("resource_type_id"),
                "warehouse_id": r.get("warehouse_id"),
                "display_id": rt.get("display_id") or f"RES-{str(r.get('id'))[:6]}",
                "name": rt.get("name") or "Relief Supply",
                "category": rt.get("category") or "Emergency supplies",
                "unit": rt.get("unit") or "units",
                "stock_level": stock,
                "min_threshold": min_th,
                "status": status,
                "warehouse_location": wh_loc,
            })
        return rows
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Supabase inventory list error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


def create_inventory_item(payload: ResourceItemCreate) -> Dict[str, Any]:
    """Add stock to a warehouse catalog item, creating it when necessary."""
    supabase = require_supabase()
    wh_id = payload.warehouse_id or _get_default_warehouse_id(supabase)
    rt = _get_or_create_resource_type(
        supabase,
        name=payload.name,
        category=payload.category,
        unit=payload.unit,
        display_id=payload.display_id,
    )
    rt_id = rt["id"]

    try:
        # Each warehouse may hold one row per resource type.  Adding an existing
        # catalog item is a restock, not a duplicate-row error.
        existing_res = (
            supabase.table("warehouse_inventory")
            .select("*")
            .eq("warehouse_id", wh_id)
            .eq("resource_type_id", rt_id)
            .limit(1)
            .execute()
        )
        if existing_res.data:
            existing = existing_res.data[0]
            res = (
                supabase.table("warehouse_inventory")
                .update({
                    "stock_level": int(existing.get("stock_level", 0)) + payload.stock_level,
                    "min_threshold": payload.min_threshold,
                    "updated_at": get_myr_now_iso(),
                })
                .eq("id", existing["id"])
                .execute()
            )
        else:
            res = supabase.table("warehouse_inventory").insert({
                "id": str(uuid4()),
                "warehouse_id": wh_id,
                "resource_type_id": rt_id,
                "stock_level": payload.stock_level,
                "min_threshold": payload.min_threshold,
            }).execute()
        if not res.data:
            raise HTTPException(status_code=500, detail="Failed to create inventory item in database")
        clear_cache()
        row = res.data[0]
        # Resolve warehouse name
        wh_name = "Central Logistics Depot"
        try:
            wh_res = supabase.table("warehouses").select("name, state, district").eq("id", wh_id).execute()
            if wh_res.data:
                wh = wh_res.data[0]
                wh_name = f"{wh.get('name')} ({wh.get('district', '')}, {wh.get('state', '')})"
        except Exception:
            pass

        return {
            "id": row["id"],
            "resource_type_id": rt_id,
            "warehouse_id": wh_id,
            "display_id": rt.get("display_id"),
            "name": rt.get("name"),
            "category": rt.get("category"),
            "unit": rt.get("unit"),
            "stock_level": row["stock_level"],
            "min_threshold": row["min_threshold"],
            "status": "Critical" if row["stock_level"] == 0 else ("Low Stock" if row["stock_level"] <= row["min_threshold"] else "Sufficient"),
            "warehouse_location": wh_name,
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Supabase inventory create error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


def _find_inventory_row(supabase: Any, item_id: str) -> Optional[Dict[str, Any]]:
    """Helper to locate a warehouse_inventory row by UUID or matching resource_type."""
    res = supabase.table("warehouse_inventory").select("*, resource_types(*)").eq("id", item_id).execute()
    if res.data:
        return cast(Dict[str, Any], res.data[0])

    # Search by resource_type display_id
    res_rt = supabase.table("resource_types").select("id").ilike("display_id", item_id).execute()
    if res_rt.data:
        rt_id = res_rt.data[0]["id"]
        res_inv = supabase.table("warehouse_inventory").select("*, resource_types(*)").eq("resource_type_id", rt_id).execute()
        if res_inv.data:
            return cast(Dict[str, Any], res_inv.data[0])

    return None


def update_inventory_item(item_id: str, payload: ResourceItemUpdate) -> Dict[str, Any]:
    """Update stock levels, min threshold, or catalog details of an inventory item."""
    supabase = require_supabase()
    existing = _find_inventory_row(supabase, item_id)
    if not existing:
        raise HTTPException(status_code=404, detail=f"Inventory item {item_id} not found")
    real_id = existing["id"]
    rt_id = existing.get("resource_type_id")

    # Update warehouse_inventory stock & threshold
    inv_update: Dict[str, Any] = {}
    if payload.stock_level is not None:
        inv_update["stock_level"] = max(0, payload.stock_level)
    if payload.min_threshold is not None:
        inv_update["min_threshold"] = max(0, payload.min_threshold)
    if payload.warehouse_id is not None:
        inv_update["warehouse_id"] = payload.warehouse_id
    inv_update["updated_at"] = get_myr_now_iso()

    try:
        res = supabase.table("warehouse_inventory").update(inv_update).eq("id", real_id).execute()
        if not res.data:
            raise HTTPException(status_code=404, detail=f"Inventory item {item_id} not found")

        # Also update resource_types if name/category/unit provided
        rt_update: Dict[str, Any] = {}
        if payload.name is not None:
            rt_update["name"] = payload.name
        if payload.category is not None:
            rt_update["category"] = payload.category
        if payload.unit is not None:
            rt_update["unit"] = payload.unit
        if rt_update and rt_id:
            rt_update["updated_at"] = get_myr_now_iso()
            supabase.table("resource_types").update(rt_update).eq("id", rt_id).execute()

        clear_cache()
        updated_row = res.data[0]
        rt = existing.get("resource_types") or {}
        if rt_update:
            rt.update(rt_update)

        return {
            "id": updated_row["id"],
            "resource_type_id": rt_id,
            "warehouse_id": updated_row.get("warehouse_id"),
            "display_id": rt.get("display_id"),
            "name": rt.get("name"),
            "category": rt.get("category"),
            "unit": rt.get("unit"),
            "stock_level": updated_row.get("stock_level", 0),
            "min_threshold": updated_row.get("min_threshold", 0),
            "status": "Critical" if updated_row.get("stock_level", 0) == 0 else ("Low Stock" if updated_row.get("stock_level", 0) <= updated_row.get("min_threshold", 0) else "Sufficient"),
            "warehouse_location": "Updated Warehouse Depot",
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Supabase inventory update error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


def delete_inventory_item(item_id: str) -> None:
    """Remove an inventory item from the warehouse stock catalog.
    
    Hard-deletes the warehouse_inventory row (the resource_type catalog entry is preserved
    for audit trail and future re-stocking). Use this to fully retire an item from active
    inventory tracking.
    """
    supabase = require_supabase()
    existing = _find_inventory_row(supabase, item_id)
    if not existing:
        raise HTTPException(status_code=404, detail=f"Inventory item {item_id} not found")
    real_id = existing["id"]

    try:
        supabase.table("warehouse_inventory").delete().eq("id", real_id).execute()
        clear_cache()
        logger.info(f"Removed inventory item {item_id} ({real_id}) from warehouse stock.")
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Supabase inventory delete error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


# ─── Resource Requests ────────────────────────────────────────────────────────

def _find_request_row(supabase: Any, request_id: str) -> Optional[Dict[str, Any]]:
    """Helper to locate a resource request row by UUID or request_id (REQ-2026-001)."""
    # 1. Exact ID
    res = supabase.table("resource_requests").select("*").eq("id", request_id).execute()
    if res.data:
        return cast(Dict[str, Any], res.data[0])
    # 2. Match display_id
    res = supabase.table("resource_requests").select("*").eq("display_id", request_id).execute()
    if res.data:
        return cast(Dict[str, Any], res.data[0])
    # 3. Uppercase match
    res = supabase.table("resource_requests").select("*").eq("display_id", request_id.upper()).execute()
    if res.data:
        return cast(Dict[str, Any], res.data[0])
    return None


def _enrich_resource_requests(
    supabase: Any, requests: List[Dict[str, Any]]
) -> List[Dict[str, Any]]:
    """Resolve resource request foreign keys to the display values used by the UI.

    The API keeps the user and resource-type IDs as the source of truth, but a
    request list should not force each UI card to render those UUIDs.  Batch
    lookups avoid an N+1 query while retaining both the IDs and the resolved
    names in the response.
    """
    if not requests:
        return []

    user_ids = sorted({
        user_id
        for request in requests
        for user_id in (
            request.get("requested_by_user_id"),
            request.get("approved_by_user_id"),
        )
        if user_id
    })
    resource_type_ids = sorted({
        resource_type_id
        for request in requests
        if (resource_type_id := request.get("resource_type_id"))
    })

    users_by_id: Dict[str, Dict[str, Any]] = {}
    if user_ids:
        try:
            user_res = supabase.table("users").select("id, name").in_("id", user_ids).execute()
            users_by_id = {str(user["id"]): user for user in (user_res.data or [])}
        except Exception as e:
            logger.warning(f"Could not resolve resource request users: {e}")

    resource_types_by_id: Dict[str, Dict[str, Any]] = {}
    if resource_type_ids:
        try:
            type_res = (
                supabase.table("resource_types")
                .select("id, name, unit")
                .in_("id", resource_type_ids)
                .execute()
            )
            resource_types_by_id = {str(item["id"]): item for item in (type_res.data or [])}
        except Exception as e:
            logger.warning(f"Could not resolve resource request items: {e}")

    enriched: List[Dict[str, Any]] = []
    for request in requests:
        item = dict(request)
        requester = users_by_id.get(str(item.get("requested_by_user_id")))
        approver = users_by_id.get(str(item.get("approved_by_user_id")))
        resource_type = resource_types_by_id.get(str(item.get("resource_type_id")))
        item["requested_by_name"] = requester.get("name") if requester else None
        item["approved_by_name"] = approver.get("name") if approver else None
        item["item_requested"] = resource_type.get("name") if resource_type else None
        if resource_type and resource_type.get("unit"):
            item["unit"] = resource_type["unit"]
        enriched.append(item)
    return enriched


def list_resource_requests() -> List[Dict[str, Any]]:
    """Retrieve all resource and aid requests submitted by districts and shelters."""
    supabase = require_supabase()
    try:
        res = (
            supabase.table("resource_requests")
            .select("*")
            .order("requested_at", desc=True)
            .execute()
        )
        enriched_requests = _enrich_resource_requests(
            supabase, cast(List[Dict[str, Any]], res.data or [])
        )
        rows: List[Dict[str, Any]] = []
        for r in enriched_requests:
            unit = r.get("unit") or "units"

            rows.append({
                "id": r.get("id"),
                "display_id": r.get("display_id") or r.get("request_id"),
                "requested_by_user_id": r.get("requested_by_user_id"),
                "incident_id": r.get("incident_id"),
                "agency": r.get("agency"),
                "district": r.get("district"),
                "resource_type_id": r.get("resource_type_id"),
                "warehouse_id": r.get("warehouse_id"),
                "quantity_requested": r.get("quantity_requested", 1),
                "unit": unit,
                "urgency": r.get("urgency", "High"),
                "status": r.get("status", "Pending Approval"),
                "justification": r.get("justification", ""),
                "rejection_reason": r.get("rejection_reason"),
                "approved_by_user_id": r.get("approved_by_user_id"),
                "requested_by_name": r.get("requested_by_name"),
                "approved_by_name": r.get("approved_by_name"),
                "item_requested": r.get("item_requested"),
                "requested_at": r.get("requested_at") or r.get("created_at"),
                "updated_at": r.get("updated_at"),
            })
        return rows
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Supabase resource requests list error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


def create_resource_request(payload: ResourceRequestCreate) -> Dict[str, Any]:
    """Submit a new emergency relief resource request."""
    supabase = require_supabase()
    
    # Resolve resource_type_id
    rt_id = payload.resource_type_id

    current_year = get_myr_now().year
    req_id_str = payload.display_id
    if not req_id_str:
        try:
            res_all = supabase.table("resource_requests").select("display_id").like("display_id", f"REQ-{current_year}-%").execute()
            count = len(res_all.data or []) + 1
        except Exception:
            count = 1
        req_id_str = f"REQ-{current_year}-{count:03d}"

    insert_data = {
        "id": str(uuid4()),
        "display_id": req_id_str,
        "requested_by_user_id": payload.requested_by_user_id,
        "incident_id": payload.incident_id,
        "agency": payload.agency,
        "district": payload.district,
        "resource_type_id": rt_id,
        "warehouse_id": payload.warehouse_id,
        "quantity_requested": payload.quantity_requested,
        "urgency": payload.urgency,
        "status": "Pending Approval",
        "justification": payload.justification,
        "requested_at": get_myr_now_iso(),
    }

    try:
        res = supabase.table("resource_requests").insert(insert_data).execute()
        if not res.data:
            raise HTTPException(status_code=500, detail="Failed to create resource request in database")
        clear_cache()
        row = cast(Dict[str, Any], res.data[0])
        return _enrich_resource_requests(supabase, [row])[0]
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
    """Approve an emergency resource requisition and automatically deduct requested quantity from warehouse inventory."""
    supabase = require_supabase()
    existing = _find_request_row(supabase, request_id)
    if not existing:
        raise HTTPException(status_code=404, detail=f"Request {request_id} not found")
    real_id = existing["id"]
    rt_id = existing.get("resource_type_id")
    wh_id = existing.get("warehouse_id")
    qty = int(existing.get("quantity_requested", 0) or 0)

    if existing.get("status") != "Pending Approval":
        # This prevents a second approval action from deducting the same stock twice.
        return _enrich_resource_requests(supabase, [existing])[0]
    if not rt_id or not wh_id or qty <= 0:
        raise HTTPException(status_code=422, detail="A warehouse, catalog item, and positive quantity are required for approval")

    update_payload: Dict[str, Any] = {
        "status": "Approved",
        "updated_at": get_myr_now_iso(),
    }
    if approver_user_id:
        update_payload["approved_by_user_id"] = approver_user_id

    try:
        inv_res = (
            supabase.table("warehouse_inventory")
            .select("id, stock_level")
            .eq("warehouse_id", wh_id)
            .eq("resource_type_id", rt_id)
            .limit(1)
            .execute()
        )
        if not inv_res.data:
            raise HTTPException(status_code=409, detail="The requested catalog item is not stocked at the selected warehouse")
        inv_row = inv_res.data[0]
        current_stock = int(inv_row.get("stock_level", 0) or 0)
        if current_stock < qty:
            raise HTTPException(
                status_code=409,
                detail=f"Insufficient stock: {current_stock} available, {qty} requested",
            )

        # Compare against the stock value read above so concurrent approvals cannot
        # both issue the same units.
        deduction = (
            supabase.table("warehouse_inventory")
            .update({"stock_level": current_stock - qty, "updated_at": get_myr_now_iso()})
            .eq("id", inv_row["id"])
            .eq("stock_level", current_stock)
            .execute()
        )
        if not deduction.data:
            raise HTTPException(status_code=409, detail="Inventory changed while approving; refresh and try again")

        res = (
            supabase.table("resource_requests")
            .update(update_payload)
            .eq("id", real_id)
            .eq("status", "Pending Approval")
            .execute()
        )
        if not res.data:
            # Restore the deduction when the request was changed by another approver.
            supabase.table("warehouse_inventory").update({"stock_level": current_stock}).eq("id", inv_row["id"]).eq("stock_level", current_stock - qty).execute()
            raise HTTPException(status_code=409, detail="Request was already processed; inventory was not deducted")
        logger.info(f"Deducted {qty} units from inventory {inv_row['id']}. New stock: {current_stock - qty}")

        # Add log to incident_logs if linked to incident
        if existing.get("incident_id"):
            try:
                supabase.table("incident_logs").insert({
                    "incident_id": existing["incident_id"],
                    "actor_name_snapshot": approver_name or "Resource Manager",
                    "actor_role_snapshot": "Resource Manager",
                    "actor_agency_snapshot": "NADMA EOC",
                    "action": "Resource Allocated",
                    "detail": f"Requisition {existing.get('display_id') or existing.get('request_id')} approved ({qty} units allocated).",
                    "logged_at": get_myr_now_iso(),
                }).execute()
            except Exception as le:
                logger.warning(f"Incident log on resource approve failed: {le}")

        clear_cache()
        row = cast(Dict[str, Any], res.data[0])
        return _enrich_resource_requests(supabase, [row])[0]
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
        return _enrich_resource_requests(supabase, [row])[0]
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Supabase resource request reject error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


def update_resource_request_status(request_id: str, new_status: str) -> Dict[str, Any]:
    """Update status of a resource request (e.g. Dispatched, Delivered, Fulfilled)."""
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
        return _enrich_resource_requests(supabase, [cast(Dict[str, Any], res.data[0])])[0]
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
