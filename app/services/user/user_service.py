from typing import Any, Dict, List, cast
from fastapi import HTTPException

from app.models.user import UserCreate, UserUpdate
from app.services.base import require_supabase
from app.core.logger import logger

def get_auth_field(auth_user: Any, field_name: str) -> Any:
    """Safely get a field from a Supabase Auth user object or dictionary."""
    if auth_user is None:
        return None

    if isinstance(auth_user, dict):
        return auth_user.get(field_name)

    return getattr(auth_user, field_name, None)


def list_users() -> List[Dict[str, Any]]:
    """Retrieve registered disaster command officers and personnel enriched with Supabase Auth last_active."""

    supabase = require_supabase()

    try:
        res = supabase.table("users").select("*").order("id").execute()
        users = cast(List[Dict[str, Any]], res.data or [])

        auth_users_map: Dict[str, Any] = {}
        auth_email_map: Dict[str, Any] = {}

        try:
            auth_response = supabase.auth.admin.list_users()

            if isinstance(auth_response, list):
                auth_users_list = auth_response
            else:
                auth_users_list = getattr(
                    auth_response,
                    "users",
                    []
                )

            # Build lookup maps
            for au in auth_users_list:

                uid = get_auth_field(au, "id")
                uemail = get_auth_field(au, "email")

                last_sign_in = get_auth_field(
                    au,
                    "last_sign_in_at"
                )

                if uid:
                    auth_users_map[str(uid)] = au

                if uemail:
                    auth_email_map[
                        str(uemail).strip().lower()
                    ] = au

        except Exception as ae:
            logger.warning(
                f"Could not fetch Supabase auth users "
                f"for last_active enrichment: {ae}"
            )

        for u in users:

            uid = str(u.get("id", "")).strip()

            uemail = str(
                u.get("email", "")
            ).strip().lower()

            # Match by UUID first, then email
            auth_user = (
                auth_users_map.get(uid)
                or auth_email_map.get(uemail)
            )

            last_sign_in = None

            if auth_user:

                last_sign_in = get_auth_field(
                    auth_user,
                    "last_sign_in_at"
                )

            if last_sign_in is not None:

                if hasattr(last_sign_in, "isoformat"):
                    u["last_active"] = (
                        last_sign_in.isoformat()
                    )
                else:
                    u["last_active"] = str(
                        last_sign_in
                    )

            else:
                u["last_active"] = "Never"
                
        return users

    except HTTPException:
        raise

    except Exception as e:
        logger.error(
            f"Supabase users list error: {e}"
        )

        raise HTTPException(
            status_code=500,
            detail=str(e)
        )


def create_user(payload: UserCreate, creator_name: str = "Admin") -> Dict[str, Any]:
    """Create a new user account / officer profile."""
    supabase = require_supabase()
    try:
        new_user = {
            "name": payload.name,
            "email": payload.email,
            "agency": payload.agency,
            "role": payload.role,
            "status": payload.status,
        }
        if payload.phone_number:
            new_user["phone_number"] = payload.phone_number
        res = supabase.table("users").insert(new_user).execute()
        if not res.data:
            raise HTTPException(status_code=500, detail="Failed to create user in database")
        created = res.data[0]
        logger.info(f"User {created['id']} ({payload.name}) created by {creator_name}")
        return cast(Dict[str, Any], created)
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Supabase user create error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


def update_user(user_id: str, payload: UserUpdate, actor_name: str = "Admin") -> Dict[str, Any]:
    """Update details, role, or status of a user account."""
    supabase = require_supabase()
    # Build snake_case update dict (model fields are already snake_case)
    raw = payload.model_dump(exclude_none=True)
    data: Dict[str, Any] = {}
    for field in ("name", "email", "agency", "role", "status", "phone_number", "avatar_url"):
        if field in raw:
            data[field] = raw[field]
    try:
        res = supabase.table("users").update(data).eq("id", user_id).execute()
        if not res.data:
            raise HTTPException(status_code=404, detail=f"User {user_id} not found")
        logger.info(f"User {user_id} updated by {actor_name}: {list(data.keys())}")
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


import uuid

def upload_avatar(file_bytes: bytes, filename: str, content_type: str = "image/jpeg") -> str:
    """Upload officer profile photo to Supabase storage 'avatars' bucket and return public URL."""
    supabase = require_supabase()
    bucket_name = "avatars"
    try:
        # Check / create bucket if not exists
        try:
            supabase.storage.get_bucket(bucket_name)
        except Exception:
            try:
                supabase.storage.create_bucket(bucket_name, options={"public": True})
            except Exception as be:
                logger.warning(f"Bucket check/create notice: {be}")

        ext = filename.split(".")[-1] if "." in filename else "jpg"
        file_path = f"avatar-{uuid.uuid4().hex[:12]}.{ext}"
        
        supabase.storage.from_(bucket_name).upload(
            path=file_path,
            file=file_bytes,
            file_options={"content-type": content_type, "upsert": "true"}
        )
        
        public_url = supabase.storage.from_(bucket_name).get_public_url(file_path)
        logger.info(f"Uploaded officer avatar to storage: {public_url}")
        return str(public_url)
    except Exception as e:
        logger.error(f"Avatar upload to storage bucket failed: {e}")
        raise HTTPException(status_code=500, detail=f"Avatar upload failed: {str(e)}")
