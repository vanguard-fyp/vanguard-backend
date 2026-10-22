"""FCM device token registration for push fan-out."""

from datetime import datetime, timezone
from typing import Any, Dict, Optional, cast

from fastapi import HTTPException

from app.services.base import require_supabase
from app.core.logger import logger


def _location(
    lat: Optional[float], lng: Optional[float], state: Optional[str], district: Optional[str]
) -> Dict[str, Any]:
    """Canonical area for the device, or {} when the app sent no location.

    A point is resolved to its administrative area; a state/district name is
    matched to the canonical name. The push worker targets devices by these.
    """
    from app.services.geo import administrative_area_service as aas

    area: Optional[Dict[str, Any]] = None
    point: Dict[str, Any] = {}
    if lat is not None and lng is not None:
        try:
            la, lo = float(lat), float(lng)
        except (TypeError, ValueError):
            raise HTTPException(status_code=422, detail="lat and lng must be numbers")
        if not (-90 <= la <= 90 and -180 <= lo <= 180):
            raise HTTPException(status_code=422, detail="lat/lng out of range")
        area = aas.resolve_area_for_point(la, lo)
        point = {"lat": round(la, 6), "lng": round(lo, 6)}
    elif state:
        area = aas.find_area(state, district) if district else None
        if area is None:
            # State only (or an unknown district): keep the canonical state name.
            states = {aas._norm_name(a.get("state")): a.get("state") for a in aas._cached_areas()}
            canonical = states.get(aas._norm_name(state))
            if canonical is None:
                raise HTTPException(status_code=422, detail=f"Unknown state '{state}'")
            return {"state": canonical, "district": None, "administrative_area_id": None,
                    "lat": None, "lng": None, "location_updated_at": datetime.now(timezone.utc).isoformat()}
    else:
        return {}
    return {
        "state": area.get("state") if area else None,
        "district": area.get("district") if area else None,
        "administrative_area_id": area.get("id") if area else None,
        "lat": point.get("lat"),
        "lng": point.get("lng"),
        "location_updated_at": datetime.now(timezone.utc).isoformat(),
    }


def register_device_token(
    token: str,
    platform: str = "android",
    user_id: Optional[str] = None,
    *,
    lat: Optional[float] = None,
    lng: Optional[float] = None,
    state: Optional[str] = None,
    district: Optional[str] = None,
    clear_location: bool = False,
) -> Dict[str, Any]:
    """Upsert an FCM device token so the push fan-out can target this device.

    Location is optional (only with the citizen's consent). Without it the
    device keeps its last known area; ``clear_location`` removes it.
    """
    supabase = require_supabase()
    if not token:
        raise HTTPException(status_code=422, detail="token is required")
    payload: Dict[str, Any] = {
        "token": token,
        "platform": platform if platform in ("android", "ios", "web") else "android",
        "user_id": user_id,
        "is_active": True,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    if clear_location:
        payload.update(state=None, district=None, administrative_area_id=None, lat=None, lng=None,
                       location_updated_at=None)
    else:
        payload.update(_location(lat, lng, state, district))
    try:
        res = supabase.table("device_tokens").upsert(payload, on_conflict="token").execute()
        return cast(Dict[str, Any], (res.data or [payload])[0])
    except Exception as e:
        logger.error(f"Device token register error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


def unregister_device_token(token: str) -> Dict[str, Any]:
    """Stop pushes to this device (logout, or notifications turned off)."""
    if not token:
        raise HTTPException(status_code=422, detail="token is required")
    supabase = require_supabase()
    supabase.table("device_tokens").update({"is_active": False}).eq("token", token).execute()
    return {"token": token, "is_active": False}
