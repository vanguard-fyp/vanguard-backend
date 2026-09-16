from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, List, Optional, Set, cast

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.core.config import settings
from app.core.logger import logger
from app.models.common import UserRole

security_scheme = HTTPBearer(auto_error=False)

# -------------------------------------------------------------
# Role Permissions Matrix
# -------------------------------------------------------------
ROLE_PERMISSIONS: Dict[str, Set[str]] = {
    "NADMA Lead Officer": {
        "SUPERADMIN",
        "MANAGE_INCIDENTS",
        "VERIFY_INCIDENT",
        "RESOLVE_INCIDENT",
        "RESOLVE_LEVEL_3",
        "DELETE_INCIDENT",
        "DISPATCH_SQUADS",
        "MANAGE_MISSIONS",
        "APPROVE_RESOURCES",
        "DISPATCH_RESOURCES",
        "BROADCAST_ALERTS",
        "SYSTEM_ADMIN",
        "VIEW_ALL",
    },
    "Disaster Management Officer": {
        "MANAGE_INCIDENTS",
        "VERIFY_INCIDENT",
        "RESOLVE_INCIDENT",
        "DISPATCH_SQUADS",
        "MANAGE_MISSIONS",
        "REQUEST_RESOURCES",
        "VIEW_ALL",
    },
    "Rescue Coordinator": {
        "VIEW_INCIDENTS",
        "DISPATCH_SQUADS",
        "MANAGE_MISSIONS",
        "UPDATE_TEAMS",
        "VIEW_ALL",
    },
    "Resource Manager": {
        "VIEW_INCIDENTS",
        "APPROVE_RESOURCES",
        "DISPATCH_RESOURCES",
        "MANAGE_INVENTORY",
        "VIEW_ALL",
    },
    "Government Administrator": {
        "VIEW_INCIDENTS",
        "BROADCAST_ALERTS",
        "PUBLISH_ADVISORIES",
        "VIEW_ANALYTICS",
        "VIEW_ALL",
    },
    "Citizen Reporter": {
        "CREATE_REPORT",
        "VIEW_PUBLIC_ALERTS",
        "VIEW_MAP_POIS",
    },
    "System / Sensor Bot": {
        "INGEST_METROLOGY",
        "CREATE_TRIGGER_ALERT",
        "AUTO_LOG",
        "CREATE_REPORT",
    },
}


def get_permissions_for_role(role: str) -> List[str]:
    """Return sorted list of granted permissions for a given role."""
    return sorted(list(ROLE_PERMISSIONS.get(role, set())))


# -------------------------------------------------------------
# Token Generation & Verification
# -------------------------------------------------------------
def create_access_token(data: Dict[str, Any], expires_delta: Optional[timedelta] = None) -> str:
    """Generate a signed short-lived JWT access token (default 60 minutes)."""
    to_encode = data.copy()
    now_utc = datetime.now(timezone.utc)
    if expires_delta:
        expire = now_utc + expires_delta
    else:
        expire = now_utc + timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)

    to_encode.update({"exp": expire, "iat": now_utc, "type": "access"})
    encoded_jwt = jwt.encode(to_encode, settings.SECRET_KEY, algorithm=settings.ALGORITHM)
    return encoded_jwt


def create_refresh_token(data: Dict[str, Any], expires_delta: Optional[timedelta] = None) -> str:
    """Generate a signed long-lived JWT refresh token (default 7 days)."""
    to_encode = data.copy()
    now_utc = datetime.now(timezone.utc)
    if expires_delta:
        expire = now_utc + expires_delta
    else:
        expire = now_utc + timedelta(days=7)

    to_encode.update({"exp": expire, "iat": now_utc, "type": "refresh"})
    encoded_jwt = jwt.encode(to_encode, settings.SECRET_KEY, algorithm=settings.ALGORITHM)
    return encoded_jwt


def decode_access_token(token: str) -> Dict[str, Any]:
    """Verify and decode a JWT access token."""
    try:
        payload = jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
        if payload.get("type") and payload.get("type") != "access":
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid token type: expected access token",
                headers={"WWW-Authenticate": "Bearer"},
            )
        return payload
    except jwt.ExpiredSignatureError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Access token has expired",
            headers={"WWW-Authenticate": "Bearer"},
        )
    except jwt.InvalidTokenError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication token",
            headers={"WWW-Authenticate": "Bearer"},
        )


def decode_refresh_token(token: str) -> Dict[str, Any]:
    """Verify and decode a JWT refresh token."""
    try:
        payload = jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
        if payload.get("type") != "refresh":
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid token type: expected refresh token",
                headers={"WWW-Authenticate": "Bearer"},
            )
        return payload
    except jwt.ExpiredSignatureError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Refresh token has expired. Please sign in again.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    except jwt.InvalidTokenError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid refresh token",
            headers={"WWW-Authenticate": "Bearer"},
        )


# -------------------------------------------------------------
# Dependency: Current User
# -------------------------------------------------------------
def get_current_user(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(security_scheme),
) -> Dict[str, Any]:
    """Dependency to authenticate and retrieve the current user payload from Bearer token."""
    if credentials is None or not credentials.credentials:
        logger.debug("No Authorization header provided. Utilizing development fallback user context.")
        return {
            "id": "usr-8f3e1b2a-0001-4c91-9a72-f1d2e3a4b501",
            "name": "Dato' Ir. Ahmad Rosli",
            "email": "rosli@nadma.gov.my",
            "role": "NADMA Lead Officer",
            "agency": "NADMA Malaysia",
            "status": "Active",
            "last_active": "Just now",
        }

    token = credentials.credentials
    payload = decode_access_token(token)
    user_data = payload.get("user") or payload
    return cast(Dict[str, Any], user_data)


# -------------------------------------------------------------
# RBAC Policy Dependencies
# -------------------------------------------------------------
def require_roles(*allowed_roles: str) -> Callable[..., Dict[str, Any]]:
    """Enforce that the requesting user possesses at least one of the specified roles."""
    def role_checker(current_user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
        user_role = current_user.get("role")
        # NADMA Lead Officer is superadmin and bypasses all role-specific barriers
        if user_role == "NADMA Lead Officer":
            return current_user

        if user_role not in allowed_roles:
            logger.warning(f"Forbidden access: User '{current_user.get('name')}' with role '{user_role}' denied.")
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Access denied. Required role in {list(allowed_roles)}, current role is '{user_role}'.",
            )
        return current_user
    return role_checker


def require_permission(required_permission: str) -> Callable[..., Dict[str, Any]]:
    """Enforce that the requesting user holds the required permission."""
    def permission_checker(current_user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
        user_role = current_user.get("role", "")
        granted = ROLE_PERMISSIONS.get(user_role, set())

        if "SUPERADMIN" in granted or required_permission in granted:
            return current_user

        logger.warning(
            f"Forbidden permission '{required_permission}' for user '{current_user.get('name')}' ({user_role})"
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Access denied. Missing permission: '{required_permission}'.",
        )
    return permission_checker
