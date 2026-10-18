from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone, timedelta
import re
import uuid
from typing import Any, Callable, Dict, List, Set
from fastapi import HTTPException, status
from app.core.database import get_supabase_client

# Malaysia Standard Time (MYT / UTC+8)
MYR_TIMEZONE = timezone(timedelta(hours=8))


def get_myr_now() -> datetime:
    """Return current datetime in Malaysia Standard Time (UTC+8)."""
    return datetime.now(MYR_TIMEZONE)


def get_myr_now_iso() -> str:
    """Return current ISO 8601 timestamp string in Malaysia Standard Time (UTC+8)."""
    return datetime.now(MYR_TIMEZONE).isoformat()


# All fields that are NEVER direct columns in any database table.
# These are either: computed/enriched on read, join results,
# or columns that were removed in refine-schema.sql.
# prepare_for_insert and prepare_for_update call strip_virtual_fields to drop these
# before any Supabase write, so individual service functions don't need ad-hoc .pop() calls.
# NOTE: All models now use snake_case natively — to_snake_case_dict() is a no-op for them
# but is kept for any legacy dict payloads that may still come through.
_VIRTUAL_DB_FIELDS: Set[str] = {
    # ── Removed incidents columns (refine-schema dropped these) ─────────────
    "verified_by",          # TEXT field removed; only verified_by_user_id UUID remains
    "source_type",          # not a column in refine-schema incidents
    "end_date",             # alias for resolved_at, not a real column

    # ── Enrichment-only fields (set by service layer, never stored) ──────────
    "verified_by_role",
    "verified_by_agency",
    "disaster_types",       # nested join result from Supabase select("*, disaster_types(name)")
    "type",                 # human-readable name; DB uses disaster_type_id UUID FK instead
    "issued_by",            # enriched from issued_by_user_id → users.name
    "issued_by_name",       # alternative enrichment alias

    # ── Virtual computed fields ──────────────────────────────────────────────
    "trigger_alert",
    "impact_timeline",
    "administrative_district",  # enrichment: name of the canonical admin district
    "action_log",
    "coordinates",          # UI tuple; service splits to lat/lng before calling prepare_*

    # ── Mission enrichment aliases (never columns in missions table) ─────────
    "teams",
    "team_ids",
    "assignments",
    "team_name",
    "agency",               # denormalized; lives on rescue_teams via mission_assignments
    "assigned_team_id",     # old missions schema; now in mission_assignments
    "assigned_time",        # old missions schema; now mission_assignments.assigned_at
    "incident_location",    # enrichment alias from incidents.location
    "incident_title",       # enrichment alias
    "incident_state",       # enrichment alias
    "incident_district",    # enrichment alias
    "incident_display_id",  # enrichment alias

    # ── Resource enrichment fields (not DB columns) ──────────────────────────
    "warehouse_location",   # enriched from warehouses join
    "near_disaster",
    "approved_by",          # enriched from approved_by_user_id → users.name
    "requestor_name",       # enriched from requested_by_user_id → users.name
    "approver",             # input-only, not stored
    "item_requested",       # enriched from resource_types join
    "resource_category",    # enriched from resource_types.category
    "resource_item_id",     # alias for resource_type_id
    "request_user_id",      # old field name; renamed to requested_by_user_id
    "timestamp",            # legacy alias for requested_at; removed from ResourceRequestResponse
}


def require_supabase() -> Any:
    """Return the Supabase client or raise 503 if not configured."""
    client = get_supabase_client()
    if client is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database not configured. Please set SUPABASE_URL and SUPABASE_KEY.",
        )
    return client


def to_snake_case_dict(d: Any) -> Any:
    """Recursively convert camelCase dictionary keys to snake_case for Supabase database operations."""
    if isinstance(d, dict):
        return {
            re.sub(r'(?<!^)(?=[A-Z])', '_', k).lower(): to_snake_case_dict(v)
            for k, v in d.items()
        }
    elif isinstance(d, list):
        return [to_snake_case_dict(v) for v in d]
    return d


def strip_virtual_fields(d: Dict[str, Any]) -> Dict[str, Any]:
    """Remove virtual/computed keys that have no corresponding database column."""
    return {k: v for k, v in d.items() if k not in _VIRTUAL_DB_FIELDS}


def prepare_for_insert(payload_dict: Dict[str, Any], id_prefix: str = "") -> Dict[str, Any]:
    """Convert a Pydantic model_dump() result into a clean snake_case dict
    suitable for direct Supabase INSERT — strips None values, strips virtual fields,
    and auto-generates a standard UUID if one was not provided.
    """
    snake = to_snake_case_dict({k: v for k, v in payload_dict.items() if v is not None})
    cleaned = strip_virtual_fields(snake)
    if not cleaned.get("id"):
        cleaned["id"] = str(uuid.uuid4())
    return cleaned


def prepare_for_update(payload_dict: Dict[str, Any]) -> Dict[str, Any]:
    """Convert a Pydantic model_dump() result into a clean snake_case dict
    suitable for direct Supabase UPDATE — strips None values, strips virtual fields,
    and stamps updated_at with current MYR (UTC+8) timestamp.
    """
    snake = to_snake_case_dict({k: v for k, v in payload_dict.items() if v is not None})
    cleaned = strip_virtual_fields(snake)
    cleaned["updated_at"] = get_myr_now_iso()
    return cleaned




# Leaf lookups only (a task here must never submit to this pool), so it cannot deadlock.
_lookup_pool = ThreadPoolExecutor(max_workers=16, thread_name_prefix="lookup")


def run_parallel(*fns: Callable[[], Any]) -> List[Any]:
    """Run independent Supabase lookups at the same time and return their results
    in order. Each round trip to the hosted database costs ~0.4 s, so four
    sequential lookups become one round trip of wall time."""
    futures = [_lookup_pool.submit(fn) for fn in fns]
    return [f.result() for f in futures]
