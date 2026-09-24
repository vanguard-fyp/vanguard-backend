from datetime import datetime, timezone, timedelta
import re
import uuid
from typing import Any, Dict, Set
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


# TODO: ZAP Virtual fields that are NEVER direct columns in any database table (e.g. derived/enriched on read)
_VIRTUAL_DB_FIELDS: Set[str] = {
    "warehouse_location",
    "near_disaster",
    "approved_by",
    "requestor_name",
    "approver",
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


