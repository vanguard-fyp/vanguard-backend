from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field


class LoginRequest(BaseModel):
    email: str
    password: str = "password"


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
