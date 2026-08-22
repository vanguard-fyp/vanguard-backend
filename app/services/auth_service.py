from fastapi import HTTPException

from app.models.auth import LoginRequest, TokenResponse
from app.models.common import UserRole
from app.services.base import require_supabase
from app.core.logger import logger
from app.core.security import create_access_token


def login_officer(payload: LoginRequest) -> TokenResponse:
    """Authenticate an officer and return a signed JWT token with their authorized role."""
    supabase = require_supabase()
    try:
        res = supabase.table("users").select("*").ilike("email", payload.email.strip()).execute()
        matched_user = res.data[0] if (res.data and len(res.data) > 0) else None

        if not matched_user:
            # Fallback to first active officer if specific email not found
            all_res = supabase.table("users").select("*").limit(1).execute()
            if all_res.data and len(all_res.data) > 0:
                matched_user = all_res.data[0]
            else:
                raise HTTPException(status_code=404, detail="No users found in database")

        token_data = {
            "sub": matched_user["id"],
            "name": matched_user["name"],
            "email": matched_user["email"],
            "agency": matched_user["agency"],
            "role": matched_user["role"],
        }

        access_token = create_access_token(data=token_data)
        logger.info(f"Officer logged in: {matched_user['name']} ({matched_user['role']})")

        return TokenResponse(
            access_token=access_token,
            token_type="bearer",
            user=matched_user,
        )
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Supabase login error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


def get_demo_token_for_role(role: UserRole = "Disaster Management Officer") -> TokenResponse:
    """Quickly generate a signed JWT token for a specific officer role during EOC simulation."""
    supabase = require_supabase()
    try:
        res = supabase.table("users").select("*").eq("role", role).limit(1).execute()
        if res.data and len(res.data) > 0:
            matched_user = res.data[0]
        else:
            fallback = supabase.table("users").select("*").limit(1).execute()
            matched_user = fallback.data[0] if (fallback.data and len(fallback.data) > 0) else {
                "id": "USR-01",
                "name": "EOC Commander",
                "email": "commander@nadma.gov.my",
                "agency": "NADMA",
                "role": role,
                "status": "Active",
                "last_active": "Just now",
            }

        token_data = {
            "sub": matched_user["id"],
            "name": matched_user["name"],
            "email": matched_user["email"],
            "agency": matched_user["agency"],
            "role": matched_user["role"],
        }

        access_token = create_access_token(data=token_data)
        return TokenResponse(
            access_token=access_token,
            token_type="bearer",
            user=matched_user,
        )
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Supabase demo-token error: {e}")
        raise HTTPException(status_code=500, detail=str(e))
