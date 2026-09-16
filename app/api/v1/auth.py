from typing import Any, Dict
from fastapi import APIRouter, Depends

from app.models.auth import LoginRequest, RefreshTokenRequest, TokenRefreshResponse, TokenResponse
from app.models.common import UserRole
from app.services import auth_service
from app.core.security import get_current_user

router = APIRouter(prefix="/auth", tags=["Authentication & Access Token"])


@router.post("/login", response_model=TokenResponse)
def login(payload: LoginRequest) -> TokenResponse:
    """Authenticate an officer/citizen and return signed access & refresh tokens."""
    return auth_service.login_officer(payload)


@router.post("/refresh", response_model=TokenRefreshResponse)
def refresh_session(payload: RefreshTokenRequest) -> TokenRefreshResponse:
    """Exchange a valid refresh token for a new access token and refreshed refresh token."""
    return auth_service.refresh_token_session(payload)


@router.post("/demo-token", response_model=TokenResponse)
def get_demo_token(role: UserRole = "NADMA Lead Officer") -> TokenResponse:
    """Quickly generate a signed JWT session for a specific role (Lead Officer, Commander, Citizen, etc.)."""
    return auth_service.get_demo_token_for_role(role)


@router.post("/logout")
def logout() -> Dict[str, str]:
    """Invalidate or record officer logout from the active EOC terminal."""
    return {"message": "Logged out successfully", "status": "ok"}


@router.get("/me")
def get_current_authenticated_user(current_user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
    """Validate active JWT access token and return verified user profile with role permissions."""
    from app.core.security import get_permissions_for_role
    role = current_user.get("role", "")
    permissions = get_permissions_for_role(role)
    return {
        **current_user,
        "permissions": permissions,
    }
