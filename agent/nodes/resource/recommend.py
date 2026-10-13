"""Resource node 6: ``recommend`` (code math + LLM rationale text, Req 4.7).

Produces the allocation recommendation. The quantities are computed entirely in
application code (Req 4.3, 4.7); the LLM is used **only** to draft the
human-readable rationale text (Req 4.4). On any LLM failure a deterministic
fallback rationale is composed in code so the pipeline always produces a
non-empty rationale.

Quantity math (deterministic, Req 4.7)
======================================
    recommended_qty = min(quantity_requested, available_qty)
    shortage_qty    = max(0, quantity_requested - available_qty)

so ``recommended_qty + shortage_qty == quantity_requested`` always holds.

Abort guard (Req 4.9)
=====================
When the pipeline has aborted (e.g. a missing inventory record left by
``get_inventory``), no recommendation is produced: ``recommended_qty`` and
``shortage_qty`` are left ``None`` and no rationale is drafted.
"""

from __future__ import annotations

from app.core.logger import logger
from agent.state.resource_state import ResourceState


def _as_non_negative_int(value: object, default: int = 0) -> int:
    """Coerce ``value`` to a non-negative int, falling back to ``default``."""
    if isinstance(value, bool):
        return default
    if isinstance(value, int):
        return value if value > 0 else 0
    if isinstance(value, float):
        return int(value) if value > 0 and value == int(value) else 0
    if isinstance(value, str):
        try:
            parsed = int(value.strip())
        except (ValueError, TypeError):
            return default
        return parsed if parsed > 0 else 0
    return default


def _fallback_rationale(
    *,
    resource_type_id: str | None,
    quantity_requested: int,
    available_qty: int,
    recommended_qty: int,
    shortage_qty: int,
    availability_status: str | None,
    urgency: str | None,
) -> str:
    """Compose a deterministic rationale when the LLM is unavailable.

    Always returns a non-empty string so the downstream recommendation record
    satisfies its ``rationale`` min-length constraint (Req 4.4).
    """
    status_text = availability_status or "unknown"
    base = (
        f"Recommended allocation of {recommended_qty} unit(s) of resource "
        f"{resource_type_id or 'unspecified'} against a request for "
        f"{quantity_requested} (available: {available_qty}; inventory status: "
        f"{status_text}; urgency: {urgency or 'unspecified'})."
    )
    if shortage_qty > 0:
        base += (
            f" Demand exceeds supply, so a partial allocation is recommended "
            f"with a shortage of {shortage_qty} unit(s)."
        )
    else:
        base += " The full requested quantity can be met from available stock."
    return base


def recommend(state: ResourceState) -> ResourceState:
    """Compute the allocation recommendation and draft its rationale (Req 4.7).

    Args:
        state: Resource state carrying ``quantity_requested`` and
            ``available_qty`` (plus optional context used only for the
            rationale text).

    Returns:
        The same ``state`` with ``recommended_qty``, ``shortage_qty`` and
        ``recommendation_rationale`` set. On an aborted pipeline, no
        recommendation is produced and those fields are left ``None``.
    """
    if state.get("abort"):
        state["recommended_qty"] = None
        state["shortage_qty"] = None
        state["recommendation_rationale"] = None
        return state

    quantity_requested = _as_non_negative_int(state.get("quantity_requested"))
    available_qty = _as_non_negative_int(state.get("available_qty"))

    # Deterministic quantity math (Req 4.7) — never delegated to the LLM.
    recommended_qty = min(quantity_requested, available_qty)
    shortage_qty = max(0, quantity_requested - available_qty)

    state["recommended_qty"] = recommended_qty
    state["shortage_qty"] = shortage_qty

    resource_type_id = state.get("resource_type_id")
    availability_status = state.get("availability_status")
    urgency = state.get("urgency")
    incident_priority = state.get("incident_priority")

    rationale: str | None = None
    try:
        # Lazy import so importing this module performs no SDK/credential access
        # and tests that monkeypatch tools never need Gemini configured.
        from agent.models.llm import generate_text
        from agent.prompts.resources.allocate import (
            build_allocation_rationale_prompt,
        )

        prompt = build_allocation_rationale_prompt(
            resource_type_id=resource_type_id,
            quantity_requested=quantity_requested,
            available_qty=available_qty,
            recommended_qty=recommended_qty,
            shortage_qty=shortage_qty,
            availability_status=availability_status,
            urgency=urgency,
            incident_priority=incident_priority,
        )
        drafted = generate_text(prompt)
        if drafted and drafted.strip():
            rationale = drafted.strip()
    except Exception as exc:  # noqa: BLE001 - degrade gracefully, never raise
        logger.warning(
            "resource.recommend: LLM rationale draft failed (%s); using "
            "deterministic fallback rationale.",
            exc,
        )

    if not rationale:
        rationale = _fallback_rationale(
            resource_type_id=resource_type_id,
            quantity_requested=quantity_requested,
            available_qty=available_qty,
            recommended_qty=recommended_qty,
            shortage_qty=shortage_qty,
            availability_status=availability_status,
            urgency=urgency,
        )

    state["recommendation_rationale"] = rationale
    return state


__all__ = ["recommend"]
