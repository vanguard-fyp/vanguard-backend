from typing import Any, Dict, List, Optional, Tuple, cast
from uuid import uuid4
from fastapi import HTTPException

from app.core.cache import ttl_cache
from app.services.base import run_parallel
from app.models.resource import (
    ResourceItemCreate,
    ResourceItemUpdate,
    ResourceRequestCreate,
)
from app.services.base import (
    require_supabase,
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

    raise HTTPException(status_code=503, detail="The resource catalogue could not be saved. Please retry.")


def _get_default_warehouse_id(supabase: Any) -> str:
    """Return the ID of the first available warehouse or a fallback."""
    try:
        res = supabase.table("warehouses").select("id").limit(1).execute()
        if res.data and len(res.data) > 0:
            return str(res.data[0]["id"])
    except Exception as e:
        logger.warning(f"Could not load default warehouse: {e}")
    raise HTTPException(status_code=422, detail="Select an existing depot before adding stock.")


# ─── Inventory Catalog ────────────────────────────────────────────────────────

def _map_inventory_row(r: Dict[str, Any]) -> Dict[str, Any]:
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
    return {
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
        "updated_at": r.get("updated_at"),
    }


def list_inventory_page(
    *,
    limit: int,
    offset: int,
    warehouse_id: Optional[str] = None,
    status_filter: Optional[str] = None,
    search: Optional[str] = None,
    category: Optional[str] = None,
) -> Tuple[List[Dict[str, Any]], int]:
    """Server-side page of inventory rows (created_at asc, id asc) and filtered total.

    ``search`` matches the item name and ``category`` the resource category;
    both live on resource_types, so that embed is an inner join when used.
    """
    from app.services.pagination import paginate, search_term

    supabase = require_supabase()
    term = search_term(search)
    joined = bool(term or category)
    columns = f"*, resource_types{'!inner' if joined else ''}(*), warehouses(*)"

    def build(q: Any) -> Any:
        if warehouse_id:
            q = q.eq("warehouse_id", warehouse_id)
        if status_filter:
            q = q.eq("status", status_filter)
        if category:
            q = q.eq("resource_types.category", category)
        if term:
            q = q.ilike("resource_types.name", f"%{term}%")
        return q

    rows, total = paginate(
        supabase, "warehouse_inventory", columns, build,
        order=[("created_at", False), ("id", False)], limit=limit, offset=offset,
        count_columns="id, resource_types!inner(id)" if joined else "id",
    )
    return [_map_inventory_row(r) for r in rows], total


def list_inventory() -> List[Dict[str, Any]]:
    """Retrieve current emergency relief stock levels across central depots and warehouses."""
    supabase = require_supabase()
    try:
        res = (
            supabase.table("warehouse_inventory")
            .select("*, resource_types(*), warehouses(*)")
            .order("created_at")
            .execute()
        )
        return [_map_inventory_row(r) for r in (res.data or [])]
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


REQUISITION = "requisition"
REPLENISHMENT = "replenishment"


def request_type_of(row: Dict[str, Any]) -> str:
    """requisition = depot -> one incident; replenishment = supplier -> depot.

    Uses the request_type column; rows created before that column existed are
    classified by the old "[DEPOT REPLENISHMENT]" justification tag.
    """
    rt = row.get("request_type")
    if rt in (REQUISITION, REPLENISHMENT):
        return rt
    just = str(row.get("justification") or "").upper()
    return REPLENISHMENT if "REPLENISHMENT" in just else REQUISITION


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

    def _names(table: str, cols: str, ids: List[str]) -> Dict[str, Dict[str, Any]]:
        if not ids:
            return {}
        try:
            res = supabase.table(table).select(cols).in_("id", ids).execute()
            return {str(r["id"]): r for r in (res.data or [])}
        except Exception as e:  # noqa: BLE001 — display enrichment only
            logger.warning(f"Could not resolve {table} for resource requests: {e}")
            return {}

    # Four independent lookups: run them together instead of one after another.
    users_by_id, resource_types_by_id, warehouses_by_id, incidents_by_id = run_parallel(
        lambda: _names("users", "id, name", user_ids),
        lambda: _names("resource_types", "id, name, unit", resource_type_ids),
        lambda: _names(
            "warehouses", "id, name, district, state",
            sorted({str(r["warehouse_id"]) for r in requests if r.get("warehouse_id")}),
        ),
        lambda: _names(
            "incidents", "id, display_id, title",
            sorted({str(r["incident_id"]) for r in requests if r.get("incident_id")}),
        ),
    )

    enriched: List[Dict[str, Any]] = []
    for request in requests:
        item = dict(request)
        item["request_type"] = request_type_of(item)
        wh = warehouses_by_id.get(str(item.get("warehouse_id")))
        inc = incidents_by_id.get(str(item.get("incident_id")))
        item["warehouse_name"] = wh.get("name") if wh else None
        item["incident_display_id"] = inc.get("display_id") if inc else None
        item["incident_title"] = inc.get("title") if inc else None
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


def _map_request_row(r: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "id": r.get("id"),
        "display_id": r.get("display_id") or r.get("request_id"),
        "requested_by_user_id": r.get("requested_by_user_id"),
        "incident_id": r.get("incident_id"),
        "agency": r.get("agency"),
        "district": r.get("district"),
        "resource_type_id": r.get("resource_type_id"),
        "warehouse_id": r.get("warehouse_id"),
        "quantity_requested": r.get("quantity_requested", 1),
        "unit": r.get("unit") or "units",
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
        # flow fields (enrichment + migration 20261013/20261014); None when not recorded
        "request_type": r.get("request_type") or request_type_of(r),
        "supplier": r.get("supplier"),
        "warehouse_name": r.get("warehouse_name"),
        "incident_display_id": r.get("incident_display_id"),
        "incident_title": r.get("incident_title"),
        "approved_at": r.get("approved_at"),
        "dispatched_at": r.get("dispatched_at"),
        "delivered_at": r.get("delivered_at"),
    }


def list_resource_requests_page(
    *,
    limit: int,
    offset: int,
    status_filter: Optional[str] = None,
    exclude_status: Optional[str] = None,
    resource_type_id: Optional[str] = None,
) -> Tuple[List[Dict[str, Any]], int]:
    """Server-side page of requests (requested_at desc, id desc) and filtered total."""
    from app.services.pagination import paginate

    supabase = require_supabase()

    def build(q: Any) -> Any:
        if status_filter:
            q = q.eq("status", status_filter)
        if exclude_status:
            q = q.neq("status", exclude_status)
        if resource_type_id:
            q = q.eq("resource_type_id", resource_type_id)
        return q

    rows, total = paginate(
        supabase, "resource_requests", "*", build,
        order=[("requested_at", True), ("id", True)], limit=limit, offset=offset,
    )
    enriched = _enrich_resource_requests(supabase, rows)
    return [_map_request_row(r) for r in enriched], total


@ttl_cache(ttl_seconds=20.0)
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
        return [_map_request_row(r) for r in enriched_requests]
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Supabase resource requests list error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


def _claim_pending(supabase: Any, real_id: str, payload: Dict[str, Any]) -> Any:
    """Compare-and-set a Pending Approval request; retry without approved_at if
    that column is not migrated yet (20261014)."""
    def q(data: Dict[str, Any]) -> Any:
        return (
            supabase.table("resource_requests").update(data).eq("id", real_id)
            .eq("status", "Pending Approval").execute()
        )
    try:
        return q(payload)
    except Exception as exc:  # noqa: BLE001
        if "approved_at" not in str(exc):
            raise
        logger.warning("resource_requests.approved_at missing (apply migration 20261014)")
        return q({k: v for k, v in payload.items() if k != "approved_at"})


def _insert_request(supabase: Any, data: Dict[str, Any]) -> Any:
    """Insert; if the flow columns are not migrated yet, retry without them."""
    try:
        return supabase.table("resource_requests").insert(data).execute()
    except Exception as exc:  # noqa: BLE001
        if "request_type" not in str(exc) and "supplier" not in str(exc):
            raise
        logger.warning("resource_requests flow columns missing (apply migration 20261013); storing type in justification")
        legacy = {k: v for k, v in data.items() if k not in ("request_type", "supplier")}
        if data.get("request_type") == REPLENISHMENT and "REPLENISHMENT" not in legacy["justification"].upper():
            legacy["justification"] = f"[DEPOT REPLENISHMENT] {legacy['justification']}"
        if data.get("supplier"):
            legacy["justification"] = f"{legacy['justification']} (Supplier: {data['supplier']})"
        return supabase.table("resource_requests").insert(legacy).execute()


def _log_requisition(
    supabase: Any, row: Dict[str, Any], action: str, detail: str, actor: Optional[Dict[str, Any]]
) -> None:
    """Add a step of an incident requisition to that incident's timeline.

    Replenishments restock a depot (no incident); their trail is on the request
    row itself (requested_by, approved_by and the step timestamps). The actor
    is the signed-in user; the development fallback identity is not a real
    user row, so only its name is kept. Never fails the action itself.
    """
    if not row.get("incident_id"):
        return
    actor = actor or {}
    real = actor.get("auth_source") != "dev_fallback"
    try:
        supabase.table("incident_logs").insert({
            "incident_id": row["incident_id"],
            "actor_user_id": actor.get("id") if real else None,
            "actor_name_snapshot": actor.get("name") or "Unknown officer",
            "actor_role_snapshot": actor.get("role"),
            "actor_agency_snapshot": actor.get("agency"),
            "action": action,
            "detail": detail,
            "logged_at": get_myr_now_iso(),
        }).execute()
    except Exception as exc:  # noqa: BLE001
        logger.warning("incident log (%s) failed for %s: %s", action, row.get("display_id"), exc)


def create_resource_request(
    payload: ResourceRequestCreate, actor: Optional[Dict[str, Any]] = None
) -> Dict[str, Any]:
    """Submit a new emergency relief resource request."""
    supabase = require_supabase()
    
    rt_id = payload.resource_type_id
    req_type = payload.request_type or request_type_of({"justification": payload.justification})
    if req_type == REQUISITION and not payload.incident_id:
        raise HTTPException(status_code=422, detail="An incident requisition must name the incident it supplies.")
    if req_type == REPLENISHMENT and not payload.warehouse_id:
        raise HTTPException(status_code=422, detail="A replenishment must name the warehouse that receives the stock.")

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
        "request_type": req_type,
    }
    if payload.supplier:
        insert_data["supplier"] = payload.supplier

    try:
        res = _insert_request(supabase, insert_data)
        if not res.data:
            raise HTTPException(status_code=500, detail="Failed to create resource request in database")
        clear_cache()
        row = cast(Dict[str, Any], res.data[0])
        _log_requisition(supabase, row, "Resource Requested",
                         f"Requisition {row.get('display_id')} submitted: {row.get('quantity_requested')} units "
                         f"({row.get('urgency')} urgency).", actor)
        enriched = _enrich_resource_requests(supabase, [row])[0]
        _alert_request(enriched, "submitted", actor)
        return enriched
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Supabase resource request create error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


def _alert_request(req: Dict[str, Any], event: str, actor: Optional[Dict[str, Any]], reason: Optional[str] = None) -> None:
    """New requests go to the approvers; every later step goes back to whoever asked."""
    from app.services.notification import officer_alerts

    ref = req.get("display_id") or "Request"
    what = f"{int(req.get('quantity_requested') or 0):,} {req.get('unit') or 'units'} of {req.get('item_requested') or 'supplies'}"
    actor_id = (actor or {}).get("id")
    if event == "submitted":
        officer_alerts.notify_officers(
            "APPROVE_RESOURCES",
            title=f"{ref} waiting for approval",
            message=f"{req.get('agency') or 'An agency'} asks for {what} ({req.get('urgency') or 'Medium'} urgency).",
            type_=officer_alerts.level_type(req.get("urgency")),
            category="Resource",
            link=officer_alerts.LINK_RESOURCES,
            exclude_user_id=actor_id,
        )
        return
    text = {
        "approved": ("approved", "success", f"{what} approved and reserved; it moves to delivery next."),
        "rejected": ("rejected", "warning", f"{what} was rejected" + (f": {reason}" if reason else ".")),
        "dispatched": ("on the way", "info", f"{what} left {req.get('warehouse_name') or 'the depot'}."),
        "delivered": ("delivered", "success", f"{what} delivered."),
    }.get(event)
    if not text:
        return
    officer_alerts.notify_user(
        req.get("requested_by_user_id"),
        title=f"{ref} {text[0]}",
        message=text[2],
        type_=text[1],
        category="Resource",
        link=officer_alerts.LINK_RESOURCES,
        exclude_user_id=actor_id,
    )


def approve_resource_request(
    request_id: str,
    approver_name: Optional[str] = None,
    approver_user_id: Optional[str] = None,
    warehouse_id: Optional[str] = None,
    actor: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Approve an emergency resource requisition and automatically deduct requested quantity from warehouse inventory."""
    supabase = require_supabase()
    existing = _find_request_row(supabase, request_id)
    if not existing:
        raise HTTPException(status_code=404, detail=f"Request {request_id} not found")
    real_id = existing["id"]
    rt_id = existing.get("resource_type_id")
    # A request created without a depot gets one at approval; an assigned depot is never changed here.
    wh_id = existing.get("warehouse_id") or warehouse_id
    qty = int(existing.get("quantity_requested", 0) or 0)

    if existing.get("status") != "Pending Approval":
        # This prevents a second approval action from deducting the same stock twice.
        return _enrich_resource_requests(supabase, [existing])[0]
    if not rt_id or not wh_id or qty <= 0:
        raise HTTPException(status_code=422, detail="Choose the depot to supply from, then approve (a catalog item and positive quantity are also required)")

    now_iso = get_myr_now_iso()
    update_payload: Dict[str, Any] = {
        "status": "Approved",
        "updated_at": now_iso,
        "approved_at": now_iso,
    }
    if approver_user_id:
        update_payload["approved_by_user_id"] = approver_user_id
    if not existing.get("warehouse_id") and wh_id:
        update_payload["warehouse_id"] = wh_id

    is_replenishment = request_type_of(existing) == REPLENISHMENT

    try:
        inv_res = (
            supabase.table("warehouse_inventory")
            .select("id, stock_level")
            .eq("warehouse_id", wh_id)
            .eq("resource_type_id", rt_id)
            .limit(1)
            .execute()
        )

        if is_replenishment:
            # Approval places the order only. Stock is added when the delivery is
            # received at the warehouse (advance_resource_request -> Delivered).
            res = _claim_pending(supabase, real_id, update_payload)
            if not res.data:
                raise HTTPException(status_code=409, detail="Request was already processed")
            logger.info(f"Replenishment {real_id} approved (order placed); stock unchanged until received")
        else:
            # Downstream dispatch deducts stock from the warehouse inventory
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

            res = _claim_pending(supabase, real_id, update_payload)
            if not res.data:
                # Restore the deduction when the request was changed by another approver.
                supabase.table("warehouse_inventory").update({"stock_level": current_stock}).eq("id", inv_row["id"]).eq("stock_level", current_stock - qty).execute()
                raise HTTPException(status_code=409, detail="Request was already processed; inventory was not deducted")
            logger.info(f"Deducted {qty} units from inventory {inv_row['id']}. New stock: {current_stock - qty}")

        _log_requisition(
            supabase, existing, "Resource Allocated",
            f"Requisition {existing.get('display_id')} approved ({qty} units allocated).",
            actor or {"id": approver_user_id, "name": approver_name},
        )

        clear_cache()
        row = cast(Dict[str, Any], res.data[0])
        enriched = _enrich_resource_requests(supabase, [row])[0]
        _alert_request(enriched, "approved", actor or {"id": approver_user_id})
        return enriched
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
    actor: Optional[Dict[str, Any]] = None,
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
        _log_requisition(
            supabase, existing, "Resource Rejected",
            f"Requisition {existing.get('display_id')} rejected"
            + (f": {rejection_reason}" if rejection_reason else "."),
            actor or {"id": approver_user_id, "name": approver_name},
        )
        enriched = _enrich_resource_requests(supabase, [row])[0]
        _alert_request(enriched, "rejected", actor or {"id": approver_user_id}, rejection_reason)
        return enriched
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Supabase resource request reject error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


# Allowed logistics transitions after approval (approval/rejection have their own endpoints).
NEXT_STATUS = {"Approved": "Dispatched", "Dispatched": "Delivered"}


def _add_stock(supabase: Any, warehouse_id: str, resource_type_id: str, qty: int) -> None:
    """Add received stock with compare-and-set; creates the row if the item is new to the depot."""
    inv = (
        supabase.table("warehouse_inventory").select("id, stock_level")
        .eq("warehouse_id", warehouse_id).eq("resource_type_id", resource_type_id).limit(1).execute()
    ).data or []
    if inv:
        current = int(inv[0].get("stock_level") or 0)
        done = (
            supabase.table("warehouse_inventory")
            .update({"stock_level": current + qty, "updated_at": get_myr_now_iso()})
            .eq("id", inv[0]["id"]).eq("stock_level", current).execute()
        )
        if not done.data:
            raise HTTPException(status_code=409, detail="Inventory changed while receiving; refresh and try again")
    else:
        # status is a generated column; min_threshold stays 0 until an officer sets one.
        supabase.table("warehouse_inventory").insert({
            "warehouse_id": warehouse_id, "resource_type_id": resource_type_id,
            "stock_level": qty, "min_threshold": 0,
        }).execute()


def advance_resource_request(
    request_id: str, new_status: str, actor: Optional[Dict[str, Any]] = None
) -> Dict[str, Any]:
    """Move an approved request along its flow.

    requisition   : Approved (stock reserved) -> Dispatched (left depot) -> Delivered (at incident)
    replenishment : Approved (order placed)   -> Dispatched (in transit)  -> Delivered (received; stock added)

    Each step is claimed with a status compare-and-set, so a double click cannot
    skip a step or add received stock twice.
    """
    supabase = require_supabase()
    existing = _find_request_row(supabase, request_id)
    if not existing:
        raise HTTPException(status_code=404, detail=f"Request {request_id} not found")
    current = str(existing.get("status") or "")
    if NEXT_STATUS.get(current) != new_status:
        raise HTTPException(
            status_code=409,
            detail=f"A request in '{current}' cannot move to '{new_status}'"
            + (f"; the next step is '{NEXT_STATUS[current]}'." if current in NEXT_STATUS else "."),
        )
    real_id = existing["id"]
    now = get_myr_now_iso()
    update: Dict[str, Any] = {"status": new_status, "updated_at": now}
    update["dispatched_at" if new_status == "Dispatched" else "delivered_at"] = now
    try:
        try:
            res = supabase.table("resource_requests").update(update).eq("id", real_id).eq("status", current).execute()
        except Exception as exc:  # noqa: BLE001 — flow timestamp columns not migrated yet
            if "dispatched_at" not in str(exc) and "delivered_at" not in str(exc):
                raise
            res = (
                supabase.table("resource_requests")
                .update({"status": new_status, "updated_at": now}).eq("id", real_id).eq("status", current).execute()
            )
        if not res.data:
            raise HTTPException(status_code=409, detail="Request was updated by someone else; refresh and try again")
        if new_status == "Delivered" and request_type_of(existing) == REPLENISHMENT:
            try:
                _add_stock(supabase, str(existing["warehouse_id"]), str(existing["resource_type_id"]),
                           int(existing.get("quantity_requested") or 0))
            except Exception:
                supabase.table("resource_requests").update({"status": current}).eq("id", real_id).execute()
                raise
        clear_cache()
        _log_requisition(
            supabase, existing, "Resource Dispatched" if new_status == "Dispatched" else "Resource Delivered",
            f"Requisition {existing.get('display_id')} "
            + ("left the depot." if new_status == "Dispatched" else "delivered to the incident."),
            actor,
        )
        enriched = _enrich_resource_requests(supabase, [cast(Dict[str, Any], res.data[0])])[0]
        _alert_request(enriched, new_status.lower(), actor)
        return enriched
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Resource request transition error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


def update_resource_request_status(
    request_id: str, new_status: str, actor: Optional[Dict[str, Any]] = None
) -> Dict[str, Any]:
    """Backward-compatible alias: only valid flow transitions are accepted."""
    return advance_resource_request(request_id, new_status, actor)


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



def get_inventory_row(resource_type_id: str, warehouse_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """Return the warehouse_inventory row for a resource type (at ``warehouse_id`` when given)."""
    try:
        supabase = require_supabase()
        query = supabase.table("warehouse_inventory").select("*").eq("resource_type_id", resource_type_id)
        if warehouse_id:
            query = query.eq("warehouse_id", warehouse_id)
        result = query.order("id").limit(1).execute()
        rows = result.data or []
        return rows[0] if rows else None
    except Exception as exc:
        logger.warning(f"get_inventory_row failed for resource_type_id={resource_type_id}: {exc}")
        raise HTTPException(status_code=503, detail="Operational data is temporarily unavailable")


def get_requests_for_type(resource_type_id: str, status: Optional[str] = None) -> List[Dict[str, Any]]:
    """Return resource_requests for a resource type, optionally filtered by status."""
    try:
        supabase = require_supabase()
        query = (
            supabase.table("resource_requests")
            .select("*")
            .eq("resource_type_id", resource_type_id)
        )
        if status is not None:
            query = query.eq("status", status)
        result = query.execute()
        return list(result.data or [])
    except Exception as exc:
        logger.warning(
            f"get_requests_for_type failed for resource_type_id={resource_type_id} (status={status}): {exc}"
        )
        raise HTTPException(status_code=503, detail="Operational data is temporarily unavailable")


def get_pending_requests(status: str = "Pending Approval") -> List[Dict[str, Any]]:
    """Return pending resource_requests across all types (resource_types joined)."""
    try:
        supabase = require_supabase()
        result = (
            supabase.table("resource_requests")
            .select("*, resource_types(name, unit)")
            .eq("status", status)
            .execute()
        )
        return list(result.data or [])
    except Exception as exc:
        logger.warning(f"get_pending_requests failed (status={status}): {exc}")
        raise HTTPException(status_code=503, detail="Operational data is temporarily unavailable")


def get_low_inventory(statuses: Tuple[str, ...] = ("Critical", "Low Stock")) -> List[Dict[str, Any]]:
    """Return warehouse_inventory rows whose generated status is low/critical."""
    try:
        supabase = require_supabase()
        result = (
            supabase.table("warehouse_inventory")
            .select("*, resource_types(name, unit), warehouses(name)")
            .in_("status", list(statuses))
            .execute()
        )
        return list(result.data or [])
    except Exception as exc:
        logger.warning(f"get_low_inventory failed (statuses={statuses}): {exc}")
        raise HTTPException(status_code=503, detail="Operational data is temporarily unavailable")
