from typing import Any
from fastapi import HTTPException, status
from app.core.database import get_supabase_client


def require_supabase() -> Any:
    """Return the Supabase client or raise 503 if not configured."""
    client = get_supabase_client()
    if client is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database not configured. Please set SUPABASE_URL and SUPABASE_KEY.",
        )
    return client
