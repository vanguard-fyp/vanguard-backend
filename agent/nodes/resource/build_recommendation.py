"""Resource node 7: ``build_recommendation`` (advisory output, no DB write, Req 4.4).

Builds a validated :class:`~agent.models.schemas.AdvisoryRecommendation` for the
allocation recommendation (``entity_type='resource'``) and carries it on the
state for the caller. Nothing is persisted: resource advice is recomputed on
request by ``app/services/resource/advisory_service.py``. The ``confidence``
(0-100) and ``risk_level`` are computed in application code from the
deterministic quantity math and the request context — never by the LLM.

What this node does NOT do
==========================
It never decrements ``warehouse_inventory.stock_level``. Committing stock is a
gated side effect that requires a recorded HIL approval and an authorised role
(see :mod:`agent.guardrails.authority` — ``INVENTORY_COMMIT``), so it happens
only after human approval, not here (Req 4.5, 4.6).

Guards
======
* No recommendation is produced when the pipeline has aborted (e.g. missing
  inventory, Req 4.9) or when no recommendation quantity was produced.
* The node never raises into the graph.

Code-computed figures
=====================
``confidence`` reflects how fully the request can be met from available stock::

    confidence = round(100 * recommended_qty / quantity_requested)

so a fully-met request scores 100 and a complete shortage scores 0.

``risk_level`` escalates with both request ``urgency`` and the unmet fraction of
the request (shortage / requested):

    * ``High`` urgency with any shortage              -> Critical
    * ``High`` urgency, no shortage                   -> High
    * shortage >= 50% of the request                  -> High
    * any shortage below 50%                          -> Medium
    * no shortage (non-High urgency)                  -> Low
"""

from __future__ import annotations

from app.core.logger import logger
from agent.config.settings import agent_settings
from agent.models.schemas import AdvisoryRecommendation
from agent.state.resource_state import ResourceState


def _record_error(state: ResourceState, message: str) -> None:
    """Append ``message`` to ``state['errors']`` (creating the list if needed)."""
    errors = list(state.get("errors") or [])
    errors.append(message)
    state["errors"] = errors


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


def compute_confidence(quantity_requested: int, recommended_qty: int) -> int:
    """Confidence (0-100) that the recommendation satisfies the request.

    Equals the percentage of the request that can be met from available stock,
    rounded to the nearest integer and clamped into ``[0, 100]``. A fully-met
    request scores 100; a complete shortage scores 0.
    """
    if quantity_requested <= 0:
        return 0
    pct = round(100 * recommended_qty / quantity_requested)
    return max(0, min(100, pct))


def compute_risk_level(
    urgency: str | None, quantity_requested: int, shortage_qty: int
) -> str:
    """Risk level escalating with request urgency and the unmet fraction.

    See the module docstring for the exact escalation table.
    """
    is_high_urgency = bool(urgency) and str(urgency).strip().lower() == "high"
    has_shortage = shortage_qty > 0
    shortage_fraction = (
        shortage_qty / quantity_requested if quantity_requested > 0 else 0.0
    )

    if is_high_urgency and has_shortage:
        return "Critical"
    if is_high_urgency:
        return "High"
    if shortage_fraction >= 0.5:
        return "High"
    if has_shortage:
        return "Medium"
    return "Low"


def build_recommendation(state: ResourceState) -> ResourceState:
    """Build the allocation recommendation (Req 4.4). No DB write, no stock change.

    Args:
        state: Resource state carrying the computed ``recommended_qty``,
            ``shortage_qty`` and ``recommendation_rationale``.

    Returns:
        The same ``state`` with ``recommendation`` set to the record dict, or
        left ``None`` when the pipeline aborted or produced no quantity.
    """
    state.setdefault("recommendation", None)

    # Guard: aborted pipeline (e.g. missing inventory, Req 4.9).
    if state.get("abort"):
        return state

    recommended_qty = state.get("recommended_qty")
    if recommended_qty is None:
        return state

    quantity_requested = _as_non_negative_int(state.get("quantity_requested"))
    recommended_qty = _as_non_negative_int(recommended_qty)
    shortage_qty = _as_non_negative_int(state.get("shortage_qty"))
    urgency = state.get("urgency")
    resource_type_id = state.get("resource_type_id")

    rationale = state.get("recommendation_rationale") or (
        f"Recommended allocation of {recommended_qty} unit(s) for resource "
        f"{resource_type_id or 'unspecified'}."
    )
    action_text = (
        f"Allocate {recommended_qty} unit(s) of the requested resource"
        + (f" (shortage: {shortage_qty})" if shortage_qty > 0 else "")
    )

    try:
        record = AdvisoryRecommendation(
            entity_type="resource",
            entity_id=str(resource_type_id or "unspecified"),
            action_text=action_text,
            rationale=rationale,
            confidence=compute_confidence(quantity_requested, recommended_qty),
            risk_level=compute_risk_level(urgency, quantity_requested, shortage_qty),  # type: ignore[arg-type]
            model_used=agent_settings.GEMINI_MODEL_DEFAULT,
        )
    except Exception as exc:  # noqa: BLE001 - never raise into the graph
        logger.error("resource.build_recommendation: invalid record: %s", exc)
        _record_error(state, f"build_recommendation: invalid recommendation record: {exc}")
        return state

    state["recommendation"] = record.model_dump(mode="json")
    return state


__all__ = ["build_recommendation", "compute_confidence", "compute_risk_level"]
