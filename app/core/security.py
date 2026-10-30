from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, List, Optional, Set, cast

import jwt
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.core.config import settings
from app.core.logger import logger
from app.models.common import UserRole

security_scheme = HTTPBearer(auto_error=False)

# Role Permissions Matrix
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
        "APPROVE_RESOURCES",
        "DISPATCH_RESOURCES",
        "BROADCAST_ALERTS",
        "REQUEST_RESOURCES",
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


def _resolve_supabase_user(token: str) -> Optional[Dict[str, Any]]:
    """Resolve a citizen from a Supabase-issued JWT after Supabase verifies it."""
    try:
        from app.core.database import get_supabase_client

        supabase = get_supabase_client()
        if supabase is None:
            return None
        auth_response = supabase.auth.get_user(token)
        auth_user = getattr(auth_response, "user", None)
        if auth_user is None:
            auth_user = getattr(getattr(auth_response, "data", None), "user", None)
    except Exception as e:
        logger.debug(f"Supabase token validation failed: {e}")
        return None

    if isinstance(auth_user, dict):
        user_id = auth_user.get("id")
        email = auth_user.get("email")
        meta = auth_user.get("user_metadata") or {}
    else:
        user_id = getattr(auth_user, "id", None)
        email = getattr(auth_user, "email", None)
        meta = getattr(auth_user, "user_metadata", None) or {}
    if not user_id:
        return None
    email = email or meta.get("email")
    name = meta.get("name") or meta.get("full_name") or (email.split("@")[0] if email else "Citizen")

    # Enrich from the public users table when reachable.
    try:
        res = supabase.table("users").select("*").eq("id", user_id).limit(1).execute()
        if res.data:
            row = res.data[0]
            if not isinstance(row, dict):
                return {
                    "id": user_id,
                    "name": name,
                    "email": email,
                    "role": "Citizen Reporter",
                    "agency": "Public Citizen",
                    "status": "Active",
                    "last_active": "Just now",
                }

            return {
                "id": row.get("id", user_id),
                "name": row.get("name") or name,
                "email": row.get("email") or email,
                "role": row.get("role") or "Citizen Reporter",
                "agency": row.get("agency") or "Public Citizen",
                "status": row.get("status") or "Active",
                "last_active": row.get("last_active") or "Just now",
            }
    except Exception as e:
        logger.debug(f"Supabase user enrichment skipped: {e}")

    return {
        "id": user_id,
        "name": name,
        "email": email,
        "role": "Citizen Reporter",
        "agency": "Public Citizen",
        "status": "Active",
        "last_active": "Just now",
    }


def get_current_user(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(security_scheme),
) -> Dict[str, Any]:
    """Dependency to authenticate and retrieve the current user payload from Bearer token.

    Accepts either a backend-issued JWT (web dashboard / operators) or a
    Supabase access token (mobile citizens). A header is required in all environments.
    """
    if credentials is None or not credentials.credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication is required",
            headers={"WWW-Authenticate": "Bearer"},
        )

    token = credentials.credentials

    # 1. Try a backend-issued token (operator / web dashboard).
    try:
        payload = decode_access_token(token)
    except HTTPException:
        payload = None
    if payload is not None:
        from app.core.database import get_supabase_client

        user_data = payload.get("user") or payload
        try:
            client = get_supabase_client()
            if client is None:
                raise RuntimeError("Account storage is unavailable")
            rows = cast(List[Dict[str, Any]], client.table("users").select("*").eq("id", user_data.get("id")).limit(1).execute().data or [])
        except Exception as exc:
            raise HTTPException(status_code=503, detail="Your account could not be checked") from exc
        if not rows:
            raise HTTPException(status_code=401, detail="This account is no longer available")
        if rows[0].get("status") != "Active":
            raise HTTPException(status_code=403, detail="This account is inactive")
        account: Dict[str, Any] = rows[0]
        # Role and account status can change before an otherwise valid JWT expires.
        return {**user_data, **account}

    # 2. Fall back to a Supabase citizen token (mobile app).
    supa_user = _resolve_supabase_user(token)
    if supa_user is not None:
        if supa_user.get("status") != "Active":
            raise HTTPException(status_code=403, detail="This account is inactive")
        return supa_user

    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid authentication token",
        headers={"WWW-Authenticate": "Bearer"},
    )


def _verified_identity(user: Dict[str, Any]) -> Dict[str, Any]:
    import uuid

    try:
        uuid.UUID(str(user.get("id")))
    except ValueError:
        raise HTTPException(status_code=401, detail="Authentication is required")
    if user.get("auth_source") == "dev_fallback":
        raise HTTPException(status_code=401, detail="Authentication is required")
    if user.get("status", "Active") != "Active":
        raise HTTPException(status_code=403, detail="This account is inactive")
    return user


def get_authenticated_user(
    current_user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    """Private data never accepts the development fallback identity."""
    return _verified_identity(current_user)


def get_optional_authenticated_user(
    request: Request,
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(security_scheme),
) -> Optional[Dict[str, Any]]:
    """Missing credentials allow guest submission; invalid credentials never do."""
    if credentials is None:
        if request.headers.get("authorization"):
            raise HTTPException(status_code=401, detail="Invalid authentication token")
        return None
    return _verified_identity(get_current_user(credentials))


def get_sos_reporter(
    request: Request,
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(security_scheme),
) -> Optional[Dict[str, Any]]:
    """SOS submission never fails on identity: a verified user is linked as the
    reporter; a missing, expired or invalid token files it as a guest request
    (reported_by_user_id stays empty, so no account can be forged)."""
    try:
        return get_optional_authenticated_user(request, credentials)
    except HTTPException as exc:
        logger.warning("SOS accepted as guest: sign-in could not be verified (%s)", exc.detail)
        return None


def require_roles(*allowed_roles: str) -> Callable[..., Dict[str, Any]]:
    """Enforce that the requesting user possesses at least one of the specified roles.
    NADMA Lead Officer is always granted access as superadmin.
    """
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


def require_approver(required_permission: str) -> Callable[..., Dict[str, Any]]:
    """Permission check for HUMAN APPROVAL of a side effect (dispatch, allocation,
    publication). In addition to :func:`require_permission` it rejects the
    unauthenticated development fallback identity and any identity without a
    UUID user id, so the recorded approver is always a real, authenticated user
    taken from the verified token — never from the request body."""
    checker = require_permission(required_permission)

    def approver_checker(current_user: Dict[str, Any] = Depends(checker)) -> Dict[str, Any]:
        import uuid as _uuid

        if current_user.get("auth_source") == "dev_fallback":
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Approval requires a signed-in officer (no development fallback identity).",
            )
        try:
            _uuid.UUID(str(current_user.get("id")))
        except (ValueError, TypeError):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Approver identity is invalid.")
        return current_user

    return approver_checker
