"""Resource node 1: ``parse_request`` (deterministic, no LLM).

Extracts the four request fields the allocation pipeline operates on
(``resource_type_id``, ``quantity_requested``, ``urgency``, ``incident_id``)
from ``state['request']`` and validates that ``quantity_requested`` is a
positive integer. An invalid or missing quantity is flagged in
``state['errors']`` and the pipeline is marked to abort (Req 4.1a).

Pure code: no network, no LLM. Identical inputs always yield identical outputs
(Req 11.2).
"""

from __future__ import annotations

from agent.state.resource_state import ResourceState


def _append_error(state: ResourceState, message: str) -> None:
    """Append ``message`` to ``state['errors']`` and set the abort flag."""
    errors = list(state.get("errors") or [])
    errors.append(message)
    state["errors"] = errors
    state["abort"] = True


def _coerce_positive_int(value: object) -> int | None:
    """Coerce ``value`` to a positive int (> 0), else ``None``.

    Accepts ints and floats/strings that represent whole, positive numbers.
    Booleans are rejected (``True``/``False`` are not valid quantities).
    """
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if value > 0 else None
    if isinstance(value, float):
        if value <= 0 or value != int(value):
            return None
        return int(value)
    if isinstance(value, str):
        try:
            parsed = int(value.strip())
        except (ValueError, TypeError):
            return None
        return parsed if parsed > 0 else None
    return None


def parse_request(state: ResourceState) -> ResourceState:
    """Extract and validate the resource request fields (Req 4.1a).

    Reads ``state['request']`` and copies ``resource_type_id``, ``urgency``, and
    ``incident_id`` onto the top-level state, and validates
    ``quantity_requested`` as a positive integer. When the request is missing,
    the quantity is not a positive integer, or ``resource_type_id`` is absent,
    an error is recorded and ``state['abort']`` is set.

    Args:
        state: Resource state carrying the raw ``request`` dict.

    Returns:
        The same ``state`` with the extracted fields set (and an error +
        abort flag when validation fails).
    """
    request = state.get("request")
    if not isinstance(request, dict):
        _append_error(state, "parse_request: missing or invalid request payload")
        return state

    resource_type_id = request.get("resource_type_id")
    urgency = request.get("urgency")
    incident_id = request.get("incident_id")

    state["resource_type_id"] = resource_type_id if resource_type_id else None
    state["urgency"] = urgency if urgency else None
    state["incident_id"] = incident_id if incident_id else None
    warehouse_id = request.get("warehouse_id")
    state["warehouse_id"] = warehouse_id if warehouse_id else None
    state["request_id"] = request.get("id") or request.get("request_id")

    if not resource_type_id:
        _append_error(state, "parse_request: request is missing resource_type_id")

    quantity = _coerce_positive_int(request.get("quantity_requested"))
    if quantity is None:
        state["quantity_requested"] = None
        _append_error(
            state,
            "parse_request: quantity_requested must be a positive integer, got "
            f"{request.get('quantity_requested')!r}",
        )
    else:
        state["quantity_requested"] = quantity

    return state


__all__ = ["parse_request"]
