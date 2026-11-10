from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field


class LoginRequest(BaseModel):
    email: str
    password: str = "password"


class SetPasswordRequest(BaseModel):
    """An invited officer choosing their password (token comes from the invite link)."""

    access_token: str = Field(min_length=20, description="Supabase access token from the invite link")
    password: str = Field(min_length=8, max_length=72)


class RefreshTokenRequest(BaseModel):
    refresh_token: str = Field(description="Signed JWT refresh token")


class TokenResponse(BaseModel):
    access_token: str
    refresh_token: Optional[str] = None
    token_type: str = "bearer"
    expires_in: int = 3600  # seconds
    user: Dict[str, Any]
    permissions: List[str] = Field(default_factory=list)


class TokenRefreshResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int = 3600
    user: Dict[str, Any]
    permissions: List[str] = Field(default_factory=list)
