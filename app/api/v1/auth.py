from typing import Any, Dict
from fastapi import APIRouter, Depends

from app.models.auth import LoginRequest, TokenResponse
from app.models.common import UserRole
from app.services import auth_service
from app.core.security import get_current_user

router = APIRouter(prefix="/auth", tags=["Authentication & Access Token"])


@router.post("/login", response_model=TokenResponse)
def login(payload: LoginRequest) -> TokenResponse:
    """Authenticate an officer and return a signed JWT token with their authorized role from Supabase."""
    return auth_service.login_officer(payload)


@router.post("/demo-token", response_model=TokenResponse)
def get_demo_token(role: UserRole = "Disaster Management Officer") -> TokenResponse:
    """Quickly generate a signed JWT token for a specific officer role during EOC simulation."""
    return auth_service.get_demo_token_for_role(role)


@router.get("/me")
def get_current_authenticated_user(current_user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
    """Validate active JWT access token and return verified user profile."""
    return current_user
