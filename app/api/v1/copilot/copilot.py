from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from app.core.security import get_current_user
from app.services.copilot import copilot_service
from app.services.base import get_myr_now_iso

router = APIRouter(prefix="/copilot", tags=["EOC AI Copilot & Daily Tasks"])


class CopilotChatRequest(BaseModel):
    message: str = Field(max_length=4000, description="Message or query string for the Vanguard AI Sentinel")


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
    # allow | clarify | refuse_scope | refuse_action | refuse_injection | refuse_length
    guardrail: str = "allow"
    # llm = model reply; guardrail = refused by a deterministic check before any model call;
    # unavailable = no model reply could be produced (providers down / reply failed validation)
    source: str = "llm"
    model: Optional[str] = None
    # A drafted action (announcement | mission | sitrep) for the officer to edit and approve.
    # Nothing has been done: approval goes through the normal endpoints.
    proposal: Optional[Dict[str, Any]] = None


def _require_operator(current_user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
    """Copilot access is limited to operator roles (independent of the LLM)."""
    from fastapi import HTTPException

    from app.services.copilot.guardrails import is_authorised

    if not is_authorised(current_user):
        raise HTTPException(status_code=403, detail="The EOC copilot is available to EOC officers only.")
    return current_user


@router.get("/tasks", response_model=List[CopilotTask])
def get_today_tasks(
    force_refresh: bool = False,
    current_user: Dict[str, Any] = Depends(_require_operator),
) -> List[CopilotTask]:
    """Retrieve dynamic prioritized task list for the current officer based on live EOC telemetry."""
    return copilot_service.get_today_focus_tasks(current_user, force_refresh=force_refresh)  # type: ignore[return-value]


@router.post("/chat", response_model=CopilotChatResponse)
def chat_with_copilot(
    payload: CopilotChatRequest,
    current_user: Dict[str, Any] = Depends(_require_operator),
) -> CopilotChatResponse:
    """Sentinel chat: deterministic hard guardrails, then the LLM copilot.

    Authorisation, message length and prompt-injection checks run before any
    model call. Scope, clarification and requests to execute actions are judged
    by the model against the live context, and its reply is validated before it
    is returned. There is no rule-based chatbot fallback: when no model can
    answer, the response says so (``source="unavailable"``) with live counts."""
    from datetime import datetime, timezone

    from agent.workflows.copilot import run_agent_copilot_chat
    from app.services.copilot.guardrails import check_input

    verdict = check_input(payload.message)
    if verdict.decision != "allow":
        return CopilotChatResponse(
            reply=verdict.reply or "I can't help with that request.",
            timestamp=get_myr_now_iso(),
            role=current_user.get("role", ""),
            suggestions=[],
            guardrail=verdict.decision,
            source="guardrail",
        )
    return CopilotChatResponse.model_validate(
        run_agent_copilot_chat(payload.message, current_user=current_user)
    )
