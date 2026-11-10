from typing import Any, Dict, List, Optional, Union
from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.models.common.common import DEFAULT_PAGE_LIMIT, MAX_PAGE_LIMIT, Page
from app.models.user import UserCreate, UserResponse, UserUpdate
from app.services import user_service
from app.core.security import ROLE_PERMISSIONS, get_current_user, require_permission

# Fields a user may change on their OWN profile without SYSTEM_ADMIN.
_SELF_EDITABLE = {"name", "phone_number", "avatar_url"}

router = APIRouter(prefix="/users", tags=["User & Access Control"])


@router.get("", response_model=Union[List[UserResponse], Page[UserResponse]])
def list_users(
    paginated: bool = Query(False),
    search: Optional[str] = Query(None, max_length=100),
    role: Optional[str] = Query(None),
    exclude_self: bool = Query(False, description="Leave the signed-in admin out of the list"),
    limit: int = Query(DEFAULT_PAGE_LIMIT, ge=1, le=MAX_PAGE_LIMIT),
    offset: int = Query(0, ge=0),
    current_user: Dict[str, Any] = Depends(require_permission("SYSTEM_ADMIN")),
) -> Union[List[UserResponse], Page[UserResponse]]:
    """Staff accounts (SYSTEM_ADMIN only — contains personal data).

    Filtered in memory: the list is small and each row is enriched from
    Supabase Auth (last sign-in), which cannot be filtered in SQL."""
    users = [UserResponse.model_validate(u) for u in user_service.list_users()]
    if exclude_self:
        me_id, me_email = str(current_user.get("id") or ""), (current_user.get("email") or "").lower()
        users = [u for u in users if str(u.id) != me_id and (u.email or "").lower() != me_email]
    if role:
        users = [u for u in users if u.role == role]
    if search:
        term = search.lower()
        users = [
            u for u in users
            if term in (u.name or "").lower() or term in (u.email or "").lower() or term in (u.agency or "").lower()
        ]
    if paginated:
        from app.services.pagination import slice_page

        window, total = slice_page(users, limit, offset)
        return Page[UserResponse](items=window, total=total, limit=limit, offset=offset)
    return users


@router.post("", response_model=UserResponse, status_code=status.HTTP_201_CREATED)
def create_user(
    payload: UserCreate,
    current_user: Dict[str, Any] = Depends(require_permission("SYSTEM_ADMIN")),
) -> UserResponse:
    """Create a new user account / officer profile."""
    creator_name = current_user.get("name", "Admin")
    created = user_service.create_user(payload, creator_name=creator_name)
    return UserResponse.model_validate(created)


@router.post("/{user_id}/resend-invite", status_code=status.HTTP_204_NO_CONTENT)
def resend_invite(
    user_id: str,
    current_user: Dict[str, Any] = Depends(require_permission("SYSTEM_ADMIN")),
) -> None:
    """Email a fresh invite link to an officer who has not set a password yet."""
    user_service.resend_invite(user_id, actor_name=current_user.get("name", "Admin"))
    return None


@router.patch("/{user_id}", response_model=UserResponse)
def update_user(
    user_id: str,
    payload: UserUpdate,
    current_user: Dict[str, Any] = Depends(get_current_user),
) -> UserResponse:
    """Update a user. Admins may change any field; other users may only edit
    their own name, phone and avatar (role/status/email changes need SYSTEM_ADMIN)."""
    is_admin = "SYSTEM_ADMIN" in ROLE_PERMISSIONS.get(str(current_user.get("role")), set()) or \
        "SUPERADMIN" in ROLE_PERMISSIONS.get(str(current_user.get("role")), set())
    changed = set(payload.model_dump(exclude_unset=True).keys())
    if not is_admin:
        if str(current_user.get("id")) != str(user_id) or not changed <= _SELF_EDITABLE:
            raise HTTPException(status_code=403, detail="Not permitted to change these user fields.")
    actor_name = current_user.get("name", "Admin")
    updated = user_service.update_user(user_id, payload, actor_name=actor_name)
    return UserResponse.model_validate(updated)


@router.delete("/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_user(
    user_id: str,
    current_user: Dict[str, Any] = Depends(require_permission("SYSTEM_ADMIN")),
) -> None:
    """Delete a user account."""
    actor_name = current_user.get("name", "Admin")
    user_service.delete_user(user_id, actor_name=actor_name)
    return None


from fastapi import UploadFile, File

@router.post("/avatar", response_model=Dict[str, str])
async def upload_avatar(
    file: UploadFile = File(...),
    current_user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, str]:
    """Upload officer profile photo to Supabase storage 'avatars' bucket and return public URL."""
    content = await file.read()
    public_url = user_service.upload_avatar(
        content,
        file.filename or "avatar.jpg",
        file.content_type or "image/jpeg",
    )
    return {"url": public_url}
