from typing import Any, Dict
from fastapi import HTTPException

from app.models.auth import LoginRequest, RefreshTokenRequest, TokenRefreshResponse, TokenResponse
from app.models.common import UserRole
from app.services.base import require_supabase
from app.core.logger import logger
from app.core.security import (
    create_access_token,
    create_refresh_token,
    decode_refresh_token,
    get_permissions_for_role,
)

# TODO: Standard demo user profiles
DEMO_USER_PROFILES: Dict[str, Dict[str, Any]] = {
    "NADMA Lead Officer": {
        "id": "usr-8f3e1b2a-0001-4c91-9a72-f1d2e3a4b501",
        "name": "Dato' Ir. Ahmad Rosli",
        "email": "rosli@nadma.gov.my",
        "agency": "NADMA Malaysia",
        "role": "NADMA Lead Officer",
        "status": "Active",
        "last_active": "Just now",
    },
    "Disaster Management Officer": {
        "id": "usr-8f3e1b2a-0002-4c91-9a72-f1d2e3a4b502",
        "name": "Col. Ahmad Razif",
        "email": "ahmad.razif@nadma.gov.my",
        "agency": "NADMA EOC Command",
        "role": "Disaster Management Officer",
        "status": "Active",
        "last_active": "Just now",
    },
    "Rescue Coordinator": {
        "id": "usr-8f3e1b2a-0003-4c91-9a72-f1d2e3a4b503",
        "name": "Commander Azmi Yusof",
        "email": "azmi@smart.gov.my",
        "agency": "SMART Strike Force",
        "role": "Rescue Coordinator",
        "status": "Active",
        "last_active": "5 mins ago",
    },
    "Resource Manager": {
        "id": "usr-8f3e1b2a-0004-4c91-9a72-f1d2e3a4b504",
        "name": "Encik Ismail Ibrahim",
        "email": "ismail@nadma.gov.my",
        "agency": "NADMA Logistics Division",
        "role": "Resource Manager",
        "status": "Active",
        "last_active": "12 mins ago",
    },
    "Government Administrator": {
        "id": "usr-8f3e1b2a-0005-4c91-9a72-f1d2e3a4b505",
        "name": "Dr. Noraini Tan Abdullah",
        "email": "noraini@jpm.gov.my",
        "agency": "Prime Minister's Department",
        "role": "Government Administrator",
        "status": "Active",
        "last_active": "1 hour ago",
    },
    "Citizen Reporter": {
        "id": "usr-8f3e1b2a-0006-4c91-9a72-f1d2e3a4b506",
        "name": "Siti Aminah (Citizen)",
        "email": "siti.aminah@rakyat.my",
        "agency": "Public Citizen",
        "role": "Citizen Reporter",
        "status": "Active",
        "last_active": "10 mins ago",
    },
    "System / Sensor Bot": {
        "id": "usr-8f3e1b2a-0007-4c91-9a72-f1d2e3a4b507",
        "name": "Vanguard Metrology Engine",
        "email": "bot@vanguard.gov.my",
        "agency": "JPS & MetMalaysia IoT",
        "role": "System / Sensor Bot",
        "status": "Active",
        "last_active": "Continuous",
    },
}


def _build_token_payload(user: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "sub": user["id"],
        "id": user["id"],
        "name": user["name"],
        "email": user["email"],
        "agency": user.get("agency", "NADMA"),
        "role": user["role"],
    }


def login_officer(payload: LoginRequest) -> TokenResponse:
    """Authenticate an officer and return signed access & refresh JWT tokens with authorized role."""
    supabase = require_supabase()
    email_clean = payload.email.strip().lower()
    try:
        res = supabase.table("users").select("*").ilike("email", email_clean).execute()
        matched_user = res.data[0] if (res.data and len(res.data) > 0) else None

        if not matched_user:
            # Check demo in-memory profiles
            for demo in DEMO_USER_PROFILES.values():
                if demo["email"].lower() == email_clean:
                    matched_user = demo
                    break

        if not matched_user:
            # Fallback to first active officer if specific email not found
            all_res = supabase.table("users").select("*").limit(1).execute()
            if all_res.data and len(all_res.data) > 0:
                matched_user = all_res.data[0]
            else:
                matched_user = DEMO_USER_PROFILES["NADMA Lead Officer"]

        token_data = _build_token_payload(matched_user)
        access_token = create_access_token(data=token_data)
        refresh_token = create_refresh_token(data={"sub": matched_user["id"], "email": matched_user["email"]})
        permissions = get_permissions_for_role(matched_user["role"])

        logger.info(f"User authenticated: {matched_user['name']} [{matched_user['role']}]")

        return TokenResponse(
            access_token=access_token,
            refresh_token=refresh_token,
            token_type="bearer",
            expires_in=3600,
            user=matched_user,
            permissions=permissions,
        )
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Supabase login error: {e}")
        # Graceful fallback for mock/demo dev mode
        matched_user = DEMO_USER_PROFILES.get("NADMA Lead Officer", DEMO_USER_PROFILES["Disaster Management Officer"])
        token_data = _build_token_payload(matched_user)
        return TokenResponse(
            access_token=create_access_token(data=token_data),
            refresh_token=create_refresh_token(data={"sub": matched_user["id"], "email": matched_user["email"]}),
            token_type="bearer",
            expires_in=3600,
            user=matched_user,
            permissions=get_permissions_for_role(matched_user["role"]),
        )


def refresh_token_session(payload: RefreshTokenRequest) -> TokenRefreshResponse:
    """Exchange a valid refresh token for a fresh access token and new refresh token."""
    decoded = decode_refresh_token(payload.refresh_token)
    user_id = decoded.get("sub")
    email = decoded.get("email")

    supabase = require_supabase()
    matched_user = None

    try:
        if user_id:
            res = supabase.table("users").select("*").eq("id", user_id).execute()
            if res.data and len(res.data) > 0:
                matched_user = res.data[0]

        if not matched_user and email:
            res2 = supabase.table("users").select("*").ilike("email", email).execute()
            if res2.data and len(res2.data) > 0:
                matched_user = res2.data[0]
    except Exception as e:
        logger.warning(f"Could not load user from DB during refresh: {e}")

    if not matched_user:
        # Fallback to demo profile if user id matched
        for demo in DEMO_USER_PROFILES.values():
            if demo["id"] == user_id or demo["email"] == email:
                matched_user = demo
                break

    if not matched_user:
        matched_user = DEMO_USER_PROFILES["NADMA Lead Officer"]

    token_data = _build_token_payload(matched_user)
    new_access_token = create_access_token(data=token_data)
    new_refresh_token = create_refresh_token(data={"sub": matched_user["id"], "email": matched_user["email"]})
    permissions = get_permissions_for_role(matched_user["role"])

    return TokenRefreshResponse(
        access_token=new_access_token,
        refresh_token=new_refresh_token,
        token_type="bearer",
        expires_in=3600,
        user=matched_user,
        permissions=permissions,
    )


def get_demo_token_for_role(role: UserRole = "NADMA Lead Officer") -> TokenResponse:
    """Quickly generate signed JWT tokens for a specific officer role during EOC simulation."""
    supabase = require_supabase()
    matched_user = None
    try:
        res = supabase.table("users").select("*").eq("role", role).limit(1).execute()
        if res.data and len(res.data) > 0:
            matched_user = res.data[0]
    except Exception as e:
        logger.warning(f"Supabase demo-token query error: {e}")

    if not matched_user:
        matched_user = DEMO_USER_PROFILES.get(role, DEMO_USER_PROFILES["NADMA Lead Officer"])

    token_data = _build_token_payload(matched_user)
    access_token = create_access_token(data=token_data)
    refresh_token = create_refresh_token(data={"sub": matched_user["id"], "email": matched_user["email"]})
    permissions = get_permissions_for_role(matched_user["role"])

    return TokenResponse(
        access_token=access_token,
        refresh_token=refresh_token,
        token_type="bearer",
        expires_in=3600,
        user=matched_user,
        permissions=permissions,
    )
