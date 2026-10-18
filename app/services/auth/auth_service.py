from typing import cast
from typing import Any, Dict

from fastapi import HTTPException, status

from app.models.auth import LoginRequest, RefreshTokenRequest, TokenRefreshResponse, TokenResponse
from app.core.database import new_auth_client
from app.services.base import require_supabase
from app.core.logger import logger
from app.core.security import (
    create_access_token,
    create_refresh_token,
    decode_refresh_token,
    get_permissions_for_role,
)

# Web dashboard access is restricted to these two roles only.
# Citizens (Citizen Reporter) authenticate through the mobile app via Supabase
# tokens directly — they never reach this endpoint.
_WEB_ADMIN_ROLES = frozenset({"NADMA Lead Officer", "Disaster Management Officer"})


def _build_token_payload(user: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "sub": user["id"],
        "id": user["id"],
        "name": user["name"],
        "email": user["email"],
        "agency": user.get("agency", "NADMA"),
        "role": user["role"],
    }


def _enrich_user_from_db(supabase: Any, user_id: str) -> Dict[str, Any] | None:
    """Look up the public.users profile row by Supabase auth uid."""
    try:
        res = supabase.table("users").select("*").eq("id", user_id).limit(1).execute()
        if res.data and len(res.data) > 0:
            return cast(Dict[str, Any], res.data[0])
    except Exception as e:
        logger.warning(f"Could not enrich user profile from DB: {e}")
    return None


def login_officer(payload: LoginRequest) -> TokenResponse:
    """Authenticate an officer using Supabase email+password and return signed JWT tokens.

    Flow:
      1. Call supabase.auth.sign_in_with_password() — verifies the real Supabase
         Auth account (i.e. the row in auth.users seeded alongside public.users).
      2. Look up the matching public.users row by the auth uid to get the role.
      3. Reject anyone whose role is not in _WEB_ADMIN_ROLES — citizens must use
         the mobile app instead.
      4. Issue a backend-signed JWT pair (access + refresh) so the frontend can
         call the FastAPI endpoints that require Bearer tokens.
    """
    supabase = require_supabase()
    email_clean = payload.email.strip().lower()

    # ── Step 1: Supabase password authentication ─────────────────────────────
    # On a separate client: signing in on the shared service-role client would
    # switch all later backend queries to this user's token (see new_auth_client).
    auth_client = new_auth_client()
    if auth_client is None:
        raise HTTPException(status_code=503, detail="Authentication service is not configured.")
    try:
        auth_res = auth_client.auth.sign_in_with_password(
            {"email": email_clean, "password": payload.password}
        )
    except Exception as e:
        logger.warning(f"Supabase auth sign-in error for {email_clean}: {e}")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid credentials. Please check your email and password.",
        )

    # supabase-py returns an AuthResponse with a .user attribute
    auth_user = getattr(auth_res, "user", None)
    if auth_user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication failed. No user returned from Supabase.",
        )

    user_id = getattr(auth_user, "id", None) or (
        auth_user.get("id") if isinstance(auth_user, dict) else None
    )
    if not user_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication failed. Could not determine user identity.",
        )

    # ── Step 2: Enrich from public.users ─────────────────────────────────────
    db_user = _enrich_user_from_db(supabase, user_id)
    if db_user is None:
        # Auth succeeded but public.users row is missing — configuration error.
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                "Your account is not registered in the system. "
                "Contact your NADMA administrator."
            ),
        )

    # ── Step 3: Role gate — web dashboard is admin-only ──────────────────────
    role = db_user.get("role", "")
    if role not in _WEB_ADMIN_ROLES:
        logger.warning(
            f"Web login denied for {email_clean} — role '{role}' is not a web admin role."
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                "Access denied. Only NADMA Lead Officers and Disaster Management "
                "Officers may access the web Command Centre."
            ),
        )

    if db_user.get("status", "Active") != "Active":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Your account has been deactivated. Contact your administrator.",
        )

    # ── Step 4: Issue backend JWT pair ───────────────────────────────────────
    token_data = _build_token_payload(db_user)
    access_token = create_access_token(data=token_data)
    refresh_token = create_refresh_token(
        data={"sub": db_user["id"], "email": db_user["email"]}
    )
    permissions = get_permissions_for_role(role)

    logger.info(f"Web login successful: {db_user['name']} [{role}]")

    return TokenResponse(
        access_token=access_token,
        refresh_token=refresh_token,
        token_type="bearer",
        expires_in=3600,
        user=db_user,
        permissions=permissions,
    )


def refresh_token_session(payload: RefreshTokenRequest) -> TokenRefreshResponse:
    """Exchange a valid refresh token for a fresh access + refresh token pair."""
    decoded = decode_refresh_token(payload.refresh_token)
    user_id = decoded.get("sub")
    email = decoded.get("email")

    supabase = require_supabase()
    matched_user: Dict[str, Any] | None = None

    try:
        if user_id:
            res = supabase.table("users").select("*").eq("id", user_id).limit(1).execute()
            if res.data:
                matched_user = res.data[0]
        if not matched_user and email:
            res2 = supabase.table("users").select("*").ilike("email", email).limit(1).execute()
            if res2.data:
                matched_user = res2.data[0]
    except Exception as e:
        logger.warning(f"DB lookup failed during token refresh: {e}")

    if not matched_user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session expired. Please sign in again.",
        )

    role = matched_user.get("role", "")
    if role not in _WEB_ADMIN_ROLES:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access denied. This account does not have web dashboard access.",
        )

    token_data = _build_token_payload(matched_user)
    new_access = create_access_token(data=token_data)
    new_refresh = create_refresh_token(
        data={"sub": matched_user["id"], "email": matched_user["email"]}
    )

    return TokenRefreshResponse(
        access_token=new_access,
        refresh_token=new_refresh,
        token_type="bearer",
        expires_in=3600,
        user=matched_user,
        permissions=get_permissions_for_role(role),
    )
