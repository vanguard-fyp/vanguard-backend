from typing import Any, Dict, List
from fastapi import APIRouter, Depends, status

from app.models.user import UserCreate, UserResponse, UserUpdate
from app.services import user_service
from app.core.security import get_current_user

router = APIRouter(prefix="/users", tags=["User & Access Control"])


@router.get("", response_model=List[UserResponse])
def list_users() -> List[UserResponse]:
    """Retrieve registered disaster command officers and personnel."""
    users = user_service.list_users()
    return [UserResponse.model_validate(u) for u in users]


@router.post("", response_model=UserResponse, status_code=status.HTTP_201_CREATED)
def create_user(
    payload: UserCreate,
    current_user: Dict[str, Any] = Depends(get_current_user),
) -> UserResponse:
    """Create a new user account / officer profile."""
    creator_name = current_user.get("name", "Admin")
    created = user_service.create_user(payload, creator_name=creator_name)
    return UserResponse.model_validate(created)


@router.patch("/{user_id}", response_model=UserResponse)
def update_user(
    user_id: str,
    payload: UserUpdate,
    current_user: Dict[str, Any] = Depends(get_current_user),
) -> UserResponse:
    """Update details, role, or status of a user account."""
    actor_name = current_user.get("name", "Admin")
    updated = user_service.update_user(user_id, payload, actor_name=actor_name)
    return UserResponse.model_validate(updated)


@router.delete("/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_user(
    user_id: str,
    current_user: Dict[str, Any] = Depends(get_current_user),
) -> None:
    """Delete a user account."""
    actor_name = current_user.get("name", "Admin")
    user_service.delete_user(user_id, actor_name=actor_name)
    return None


from fastapi import UploadFile, File

@router.post("/avatar", response_model=Dict[str, str])
async def upload_avatar(
    file: UploadFile = File(...),
) -> Dict[str, str]:
    """Upload officer profile photo to Supabase storage 'avatars' bucket and return public URL."""
    content = await file.read()
    public_url = user_service.upload_avatar(
        content,
        file.filename or "avatar.jpg",
        file.content_type or "image/jpeg",
    )
    return {"url": public_url}
