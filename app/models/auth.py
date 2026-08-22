from typing import Any, Dict
from pydantic import BaseModel


class LoginRequest(BaseModel):
    email: str
    password: str = "password"


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: Dict[str, Any]
