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


def _invite_redirect() -> str:
    from app.core.config import settings

    return f"{settings.FRONTEND_URL.rstrip('/')}/set-password"


def _send_invite(supabase: Any, email: str, name: str) -> str:
    """Email a Supabase Auth invite and return the auth user id.

    The officer opens the link and chooses their own password; the admin never
    sets or sees it. Re-inviting someone who has not accepted yet sends a fresh link.
    """
    try:
        res = supabase.auth.admin.invite_user_by_email(
            email, {"redirect_to": _invite_redirect(), "data": {"name": name}}
        )
    except Exception as e:
        msg = str(e)
        logger.warning(f"Supabase invite failed for {email}: {msg}")
        if "already been registered" in msg.lower():
            raise HTTPException(status_code=409, detail="This email already has an active sign-in account.")
        if "rate limit" in msg.lower():
            raise HTTPException(status_code=429, detail="Too many invite emails sent. Try again later.")
        raise HTTPException(status_code=502, detail="The invite email could not be sent.")
    uid = get_auth_field(getattr(res, "user", None), "id")
    if not uid:
        raise HTTPException(status_code=502, detail="The invite email could not be sent.")
    return str(uid)


def create_user(payload: UserCreate, creator_name: str = "Admin") -> Dict[str, Any]:
    """Create an officer profile and email them an invite to set their password.

    The ``public.users`` row takes the Supabase Auth user's id, because sign-in
    looks the profile up by that id. If saving the profile fails, the auth user
    is removed again so the email can be reused.
    """
    supabase = require_supabase()
    email = payload.email.strip().lower()
    existing = supabase.table("users").select("id").ilike("email", email).limit(1).execute()
    if existing.data:
        raise HTTPException(status_code=409, detail="A user with this email already exists.")

    auth_id = _send_invite(supabase, email, payload.name)
    try:
        new_user = {
            "id": auth_id,
            "email": email,
            "name": payload.name,
            "agency": payload.agency,
            "role": payload.role,
            "status": payload.status,
        }
        if payload.phone_number:
            new_user["phone_number"] = payload.phone_number
        if payload.avatar_url:
            new_user["avatar_url"] = payload.avatar_url
        res = supabase.table("users").insert(new_user).execute()
        if not res.data:
            raise HTTPException(status_code=500, detail="Failed to create user in database")
        created = res.data[0]
        logger.info(f"User {created['id']} ({payload.name}) invited by {creator_name}")
        return cast(Dict[str, Any], created)
    except Exception as e:
        logger.error(f"Supabase user create error: {e}")
        try:
            supabase.auth.admin.delete_user(auth_id)
        except Exception as de:
            logger.warning(f"Could not remove auth user {auth_id} after failed create: {de}")
        if isinstance(e, HTTPException):
            raise
        raise HTTPException(status_code=500, detail="The user could not be saved.")


def resend_invite(user_id: str, actor_name: str = "Admin") -> None:
    """Send a fresh invite to an officer who has not set a password yet."""
    supabase = require_supabase()
    rows = supabase.table("users").select("id,email,name").eq("id", user_id).limit(1).execute().data or []
    if not rows:
        raise HTTPException(status_code=404, detail="User not found")
    row = cast(Dict[str, Any], rows[0])
    try:
        auth_user = getattr(supabase.auth.admin.get_user_by_id(user_id), "user", None)
    except Exception:
        auth_user = None
    if auth_user is None:
        raise HTTPException(
            status_code=409,
            detail="This profile has no sign-in account. Delete it and create the user again.",
        )
    if get_auth_field(auth_user, "last_sign_in_at"):
        raise HTTPException(status_code=409, detail="This user has already set a password and signed in.")
    _send_invite(supabase, str(row["email"]), str(row.get("name") or ""))
    logger.info(f"Invite re-sent to user {user_id} by {actor_name}")


def update_user(user_id: str, payload: UserUpdate, actor_name: str = "Admin") -> Dict[str, Any]:
    """Update details, role, or status of a user account."""
    supabase = require_supabase()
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
    # Remove the sign-in account too, so the person can no longer sign in and
    # the email can be invited again. Older profiles may have none.
    try:
        supabase.auth.admin.delete_user(user_id)
    except Exception as e:
        logger.info(f"No auth account removed for user {user_id}: {e}")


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
