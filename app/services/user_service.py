from typing import Any, Dict, List, cast
from fastapi import HTTPException

from app.models.user import UserCreate, UserUpdate
from app.services.base import require_supabase
from app.core.logger import logger


def list_users() -> List[Dict[str, Any]]:
    """Retrieve registered disaster command officers and personnel."""
    supabase = require_supabase()
    try:
        res = supabase.table("users").select("*").order("id").execute()
        return cast(List[Dict[str, Any]], res.data or [])
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Supabase users list error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


def create_user(payload: UserCreate, creator_name: str = "Admin") -> Dict[str, Any]:
    """Create a new user account / officer profile."""
    supabase = require_supabase()
    try:
        count_res = supabase.table("users").select("id", count="exact").execute()
        count = (count_res.count or 0) + 1
        new_user = {
            "id": f"USR-{count:02d}",
            "name": payload.name,
            "email": payload.email,
            "agency": payload.agency,
            "role": payload.role,
            "status": payload.status,
            "last_active": "Just now",
        }
        res = supabase.table("users").insert(new_user).execute()
        if not res.data:
            raise HTTPException(status_code=500, detail="Failed to create user in database")
        logger.info(f"User {new_user['id']} ({payload.name}) created by {creator_name}")
        return cast(Dict[str, Any], res.data[0])
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Supabase user create error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


def update_user(user_id: str, payload: UserUpdate, actor_name: str = "Admin") -> Dict[str, Any]:
    """Update details, role, or status of a user account."""
    supabase = require_supabase()
    data = {k: v for k, v in payload.model_dump(by_alias=True).items() if v is not None}
    try:
        res = supabase.table("users").update(data).eq("id", user_id).execute()
        if not res.data:
            raise HTTPException(status_code=404, detail=f"User {user_id} not found")
        logger.info(f"User {user_id} updated by {actor_name}: {data}")
        return cast(Dict[str, Any], res.data[0])
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Supabase user update error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


def delete_user(user_id: str, actor_name: str = "Admin") -> None:
    """Delete a user account."""
    supabase = require_supabase()
    try:
        supabase.table("users").delete().eq("id", user_id).execute()
        logger.info(f"User {user_id} deleted by {actor_name}")
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Supabase user delete error: {e}")
        raise HTTPException(status_code=500, detail=str(e))
