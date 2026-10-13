"""FCM device token registration for push fan-out."""

from datetime import datetime, timezone
from typing import Any, Dict, Optional, cast

from fastapi import HTTPException

from app.services.base import require_supabase
from app.core.logger import logger


def register_device_token(
    token: str,
    platform: str = "android",
    user_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Upsert an FCM device token so the push fan-out can target this device."""
    supabase = require_supabase()
    if not token:
        raise HTTPException(status_code=422, detail="token is required")
    payload = {
        "token": token,
        "platform": platform if platform in ("android", "ios", "web") else "android",
        "user_id": user_id,
        "is_active": True,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    try:
        res = supabase.table("device_tokens").upsert(payload, on_conflict="token").execute()
        return cast(Dict[str, Any], (res.data or [payload])[0])
    except Exception as e:
        logger.error(f"Device token register error: {e}")
        raise HTTPException(status_code=500, detail=str(e))
