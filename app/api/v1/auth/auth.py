from typing import Any, Dict

from fastapi import APIRouter, Depends

from app.models.auth import LoginRequest, RefreshTokenRequest, TokenRefreshResponse, TokenResponse
from app.services import auth_service
from app.core.security import get_authenticated_user

router = APIRouter(prefix="/auth", tags=["Authentication & Access Token"])


@router.post("/login", response_model=TokenResponse)
def login(payload: LoginRequest) -> TokenResponse:
    """Authenticate a web dashboard officer and return signed access & refresh tokens.

    Only NADMA Lead Officers and Disaster Management Officers may sign in here.
    Citizens authenticate through the mobile app using Supabase tokens directly.
    """
    return auth_service.login_officer(payload)


@router.post("/refresh", response_model=TokenRefreshResponse)
def refresh_session(payload: RefreshTokenRequest) -> TokenRefreshResponse:
    """Exchange a valid refresh token for a new access token + refreshed refresh token."""
    return auth_service.refresh_token_session(payload)


@router.post("/logout")
def logout() -> Dict[str, str]:
    """Record officer logout. Token invalidation is handled client-side by clearing storage."""
    return {"message": "Logged out successfully", "status": "ok"}


@router.get("/me")
def get_current_authenticated_user(
    current_user: Dict[str, Any] = Depends(get_authenticated_user),
) -> Dict[str, Any]:
    """Validate active JWT access token and return verified user profile with permissions."""
    from app.core.security import get_permissions_for_role

    role = current_user.get("role", "")
    permissions = get_permissions_for_role(role)
    return {**current_user, "permissions": permissions}
