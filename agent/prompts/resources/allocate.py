"""Prompt builder for drafting an allocation rationale (Req 4.4).

The LLM is used for **reasoning text only** — it writes a short, human-readable
rationale explaining the recommended allocation for a reviewing Logistics
Manager. It never computes the recommended quantity, the shortage, confidence,
or any other numeric field; all of those are derived deterministically in code
(Req 4.3, 4.7).
"""

from __future__ import annotations


def build_allocation_rationale_prompt(
    *,
    resource_type_id: str | None,
    quantity_requested: int,
    available_qty: int,
    recommended_qty: int,
    shortage_qty: int,
    availability_status: str | None,
    urgency: str | None,
    incident_priority: int | None,
) -> str:
    """Build the prompt asking the model for an allocation rationale.

    The already-computed numbers are provided to the model as fixed facts so it
    can explain them, but it is explicitly told not to recompute or override
    them.

    Args:
        resource_type_id: Identifier of the requested resource type.
        quantity_requested: The quantity the requester asked for.
        available_qty: Available quantity computed in code (stock - committed).
        recommended_qty: Recommended allocation computed in code.
        shortage_qty: Shortage computed in code (requested - available, >= 0).
        availability_status: Generated inventory status (Critical / Low Stock /
            Sufficient).
        urgency: Request urgency (e.g. High / Medium / Low).
        incident_priority: Associated incident priority score, if any.

    Returns:
        A plain-text prompt requesting a concise rationale paragraph.
    """
    priority_text = (
        str(incident_priority) if incident_priority is not None else "not provided"
    )
    status_text = availability_status or "unknown"
    partial_note = (
        "This is a PARTIAL allocation: demand exceeds what is available."
        if shortage_qty > 0
        else "The full requested quantity can be met from available stock."
    )

    return (
        "You are assisting a Logistics Manager who reviews resource allocation "
        "recommendations during a disaster response. Write a concise (2-4 "
        "sentence) RATIONALE explaining the recommended allocation below so the "
        "reviewer can quickly understand it.\n\n"
        "Do NOT recompute or change any number. Treat every figure below as a "
        "fixed fact and only explain the reasoning behind it.\n\n"
        f"Resource type: {resource_type_id or 'unspecified'}\n"
        f"Quantity requested: {quantity_requested}\n"
        f"Available quantity: {available_qty}\n"
        f"Recommended allocation: {recommended_qty}\n"
        f"Shortage: {shortage_qty}\n"
        f"Inventory status: {status_text}\n"
        f"Request urgency: {urgency or 'unspecified'}\n"
        f"Associated incident priority: {priority_text}\n\n"
        f"{partial_note}\n\n"
        "Return the rationale as plain text only."
    )


__all__ = ["build_allocation_rationale_prompt"]
