from typing import Any, Dict, Union

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app.core.security import require_approver, require_permission
from app.services.system import settings_service

router = APIRouter(prefix="/system", tags=["System Administration"])


class SettingUpdate(BaseModel):
    value: Union[int, float]


@router.get("/settings", response_model=Dict[str, Any])
def list_settings(
    current_user: Dict[str, Any] = Depends(require_permission("VIEW_ALL")),
) -> Dict[str, Any]:
    """Operational thresholds in force (value, default, bounds, where each is used).
    Readable by every officer so they can see why something was or was not flagged."""
    return settings_service.list_settings()


@router.put("/settings/{key}", response_model=Dict[str, Any])
def update_setting(
    key: str,
    body: SettingUpdate,
    current_user: Dict[str, Any] = Depends(require_approver("SYSTEM_ADMIN")),
) -> Dict[str, Any]:
    """Change one threshold (validated against its bounds; records who changed it)."""
    return settings_service.update_setting(key, body.value, current_user)


@router.delete("/settings/{key}", response_model=Dict[str, Any])
def reset_setting(
    key: str,
    current_user: Dict[str, Any] = Depends(require_approver("SYSTEM_ADMIN")),
) -> Dict[str, Any]:
    """Return one threshold to its built-in default."""
    return settings_service.reset_setting(key, current_user)
