import re
from typing import Any, Dict, Set
from fastapi import HTTPException, status
from app.core.database import get_supabase_client

# Fields present in Pydantic models but NOT in any database table.
# These are virtual/computed fields used only for display or future use.
_VIRTUAL_DB_FIELDS: Set[str] = {"display_id"}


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
    """Remove virtual/computed keys that have no corresponding database column.

    Call this on any snake_case dict immediately before a Supabase INSERT or UPDATE
    to prevent PostgREST schema cache errors (PGRST204).
    """
    return {k: v for k, v in d.items() if k not in _VIRTUAL_DB_FIELDS}


import uuid


def prepare_for_insert(payload_dict: Dict[str, Any], id_prefix: str = "") -> Dict[str, Any]:
    """Convert a Pydantic model_dump() result into a clean snake_case dict
    suitable for direct Supabase INSERT — strips None values, strips virtual fields,
    and auto-generates a clean unique id (<= 20 chars) if one was not provided.
    """
    snake = to_snake_case_dict({k: v for k, v in payload_dict.items() if v is not None})
    cleaned = strip_virtual_fields(snake)
    if not cleaned.get("id"):
        short_uuid = uuid.uuid4().hex[:8].upper()
        cleaned["id"] = f"{id_prefix}-{short_uuid}" if id_prefix else short_uuid
    return cleaned


def prepare_for_update(payload_dict: Dict[str, Any]) -> Dict[str, Any]:
    """Convert a Pydantic model_dump() result into a clean snake_case dict
    suitable for direct Supabase UPDATE — strips None values and strips virtual fields.
    """
    snake = to_snake_case_dict({k: v for k, v in payload_dict.items() if v is not None})
    return strip_virtual_fields(snake)

