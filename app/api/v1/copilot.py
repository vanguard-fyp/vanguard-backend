from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from app.core.security import get_current_user
from app.services import copilot_service

router = APIRouter(prefix="/copilot", tags=["EOC AI Copilot & Daily Tasks"])


class CopilotChatRequest(BaseModel):
    message: str = Field(description="Message or query string for the Vanguard AI Sentinel")


class CopilotTask(BaseModel):
    id: str
    category: str
    priority: str
    title: str
    description: str
    actionLabel: str
    link: str
    displayId: Optional[str] = None
    badge: Optional[str] = None
    icon: Optional[str] = None
    dueTime: Optional[str] = None


class CopilotChatResponse(BaseModel):
    reply: str
    timestamp: str
    role: str
    suggestions: List[str] = Field(default_factory=list)
    activeIncidentsCount: int = 0
    criticalCount: int = 0
    unreadAlertsCount: int = 0


@router.get("/tasks", response_model=List[CopilotTask])
def get_today_tasks(
    current_user: Dict[str, Any] = Depends(get_current_user),
) -> List[Dict[str, Any]]:
    """Retrieve dynamic prioritized task list for the current officer based on live EOC telemetry."""
    return copilot_service.get_today_focus_tasks(current_user)


@router.post("/chat", response_model=CopilotChatResponse)
def chat_with_copilot(
    payload: CopilotChatRequest,
    current_user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    """Interact with the Vanguard AI Sentinel for real-time triage guidance and disaster summaries."""
    return copilot_service.process_copilot_chat(payload.message, current_user=current_user)
